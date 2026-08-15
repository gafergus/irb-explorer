"""Single-pass retention sweep, anchored on study closure.

Selection semantics (SME answer G4, 2026-06-08: "All IRB records should
follow the OHRP regs — i.e. retention for 3 years after the study
closes", 45 CFR 46.115(b)):

- **Documents** are purgeable iff the owning study (via
  Document → Submission → Study) is `closed`, has a non-null
  `closed_at`, and that closure is older than the configured window
  (`originals_days`, 3-year floor). Documents of open or never-closed
  studies are NEVER purged, regardless of how old the documents
  themselves are — the purge clock starts at study closure, not at
  document age.
- **LLM calls with a `submission_id`** are part of the IRB record and
  use the same closure anchor via the same join (window:
  `llm_blobs_days`).
- **LLM calls without a `submission_id`** (branding extraction,
  ad-hoc admin calls) are not part of any IRB record and have no study
  to anchor to, so they keep an age-based window on `LLMCall.timestamp`
  (window: `llm_blobs_days`).
- Studies that are `closed` but have `closed_at IS NULL` (legacy data
  from before the closure clock existed) are defensively excluded —
  there is nothing to anchor the window to.

Each `retention.purged` audit payload records which anchor applied:
`"anchor": "study_closed_at"` or `"anchor": "age"`.

What this sweeper covers, stated explicitly so a table it ignores is a
decision rather than an oversight:

- `documents` blobs and `llm_calls` blobs — closure-anchored (orphan LLM
  calls with no submission are age-anchored, since there is no study).
- `element_feedback.feedback_text` — analyst prose about a submission,
  closure-anchored on `originals_days`. It is commentary ON the documents,
  so it cannot outlive them. The row itself survives with its content-free
  shape (reason codes, round, timestamps) intact.
- NOT covered: `audit_events` (design.md §21.3 — the audit trail and the
  signal events riding it have no purge column by design) and
  `element_revisions.payload` (protocol-derived model output, purged with
  the LLM blobs it was parsed from).

**What this sweeper must never touch, and why (SME ask 8.1, 2026-08-15).**

The retention ask went out asking for a per-document-kind window — twelve
numbers, one per document kind. The answer redirected it:

    "This system does not need to worry about retention of documents
    submitted for review. The system must focus on retaining the
    stipulations/outcomes/determinations of its review."

So the twelve windows were never the question. What matters is that the
*record of the review* survives: `determinations`, `stipulations`,
`determination_letters`, `revisions`. Asked whether retention should
survive a determination — an appeal window, the full record-retention
period, or indefinitely — the answer was "Full record retention period."

None of those tables has a `retention_purged_at` column and none is
touched here. :data:`NEVER_PURGED_TABLES` states that positively rather
than leaving it as an absence, and ``tests/retention/`` asserts it: a
future sweeper that grew a determination clause would be reversing an SME
decision, and should have to delete a test to do it.

The document windows below stay because they are harmless and already
built — the 3-year-after-closure anchor is the G4 headline answer and is
unchanged. They are simply not what the system is for.

`run_retention_sweep()` is idempotent and safe to invoke repeatedly: rows
with `retention_purged_at IS NOT NULL` are skipped. It runs **on demand**,
from the admin panel — SME ask 8.1 Q5, asked how often the sweep should
run: "Only when needed?" No scheduled invocation is wired, and adding one
would be a decision, not a completion.
"""

from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from audit.log import record_event
from db.models import (
    Document,
    ElementFeedback,
    LLMCall,
    Study,
    StudyStatus,
    Submission,
)
from db.session import SessionLocal
from ingest.storage import get_storage_backend
from settings.models import RetentionSettings
from settings.store import SettingsGroup, get_group

log = logging.getLogger(__name__)

ANCHOR_STUDY_CLOSED_AT = "study_closed_at"
ANCHOR_AGE = "age"

#: Tables the sweep must never reach. SME ask 8.1 (2026-08-15): "The system
#: must focus on retaining the stipulations/outcomes/determinations of its
#: review", kept for the "Full record retention period".
#:
#: Stated as data rather than left as an absence, so the rule is greppable and
#: testable. ``tests/retention/`` asserts none of these appears in this module.
NEVER_PURGED_TABLES: frozenset[str] = frozenset(
    {
        "determinations",
        "stipulations",
        "determination_letters",
        "revisions",
        # Already excluded on separate grounds (design.md §21.3): the audit
        # trail is the tamper-evident record and has no purge column at all.
        "audit_events",
    }
)


@dataclass(frozen=True, slots=True)
class RetentionSweepReport:
    documents_purged: int
    llm_calls_purged: int
    feedback_purged: int
    blob_delete_failures: int
    ran_at: datetime


def _now() -> datetime:
    # datetime.now(UTC) is timezone-aware; SQLite strips tzinfo on write so
    # DB columns stay naive, and SQLAlchemy handles the aware→naive comparison
    # in WHERE clauses without error (verified in tests).
    return datetime.now(UTC)


def _document_blob_locators(row: Document) -> list[str]:
    locators: list[str] = []
    for attr in ("original_path", "parsed_path", "deidentified_path"):
        val = getattr(row, attr, None)
        if val:
            locators.append(val)
    return locators


def _purge_documents(
    session: Session,
    *,
    sweep_at: datetime,
    cutoff: datetime,
    user_id: str | None,
) -> tuple[int, int]:
    """Purge documents of studies closed before `cutoff`. Returns
    (documents_purged, blob_delete_failures)."""
    backend = get_storage_backend()
    purged = 0
    failures = 0
    doc_rows = list(
        session.scalars(
            select(Document)
            .join(Submission, Document.submission_id == Submission.id)
            .join(Study, Submission.study_id == Study.id)
            .where(
                Document.retention_purged_at.is_(None),
                Study.status == StudyStatus.CLOSED,
                Study.closed_at.is_not(None),
                Study.closed_at < cutoff,
            )
        )
    )
    for row in doc_rows:
        blobs_deleted: list[str] = []
        for locator in _document_blob_locators(row):
            try:
                backend.delete(locator)
                blobs_deleted.append(locator)
            except Exception as exc:
                failures += 1
                log.warning(
                    "retention.delete_failed locator=%s error=%s",
                    locator,
                    exc,
                )
        row.retention_purged_at = sweep_at
        record_event(
            event_type="retention.purged",
            user_id=user_id,
            submission_id=row.submission_id,
            payload={
                "kind": "document",
                "document_id": row.id,
                "blobs_deleted": len(blobs_deleted),
                "created_at": row.created_at.isoformat(),
                "anchor": ANCHOR_STUDY_CLOSED_AT,
            },
            session=session,
        )
        purged += 1
    return purged, failures


def _purge_element_feedback(
    session: Session,
    *,
    sweep_at: datetime,
    cutoff: datetime,
    user_id: str | None,
) -> int:
    """Redact analyst feedback prose for studies closed before `cutoff`.

    Without this, ``element_feedback.feedback_text`` would be the only analyst
    prose in the system with NO retention clock — it would outlive the very
    documents it describes. It rides the ``originals_days`` anchor because it
    is commentary ON those documents.

    The row survives with its reason codes, round, and timestamps intact: the
    content-free shape of the interaction is what the signal stream and the
    audit trail are built on, and it identifies no one. Only the prose and its
    hash are cleared.
    """
    purged = 0
    rows = list(
        session.scalars(
            select(ElementFeedback)
            .join(Submission, ElementFeedback.submission_id == Submission.id)
            .join(Study, Submission.study_id == Study.id)
            .where(
                ElementFeedback.retention_purged_at.is_(None),
                ElementFeedback.feedback_text.is_not(None),
                Study.status == StudyStatus.CLOSED,
                Study.closed_at.is_not(None),
                Study.closed_at < cutoff,
            )
        )
    )
    for row in rows:
        row.feedback_text = None
        row.feedback_text_sha256 = None
        row.retention_purged_at = sweep_at
        record_event(
            event_type="retention.purged",
            user_id=user_id,
            submission_id=row.submission_id,
            payload={
                "kind": "element_feedback",
                "feedback_id": row.id,
                "element_type": row.element_type,
                "created_at": row.created_at.isoformat(),
                "anchor": ANCHOR_STUDY_CLOSED_AT,
            },
            session=session,
        )
        purged += 1
    return purged


def _purge_llm_calls(
    session: Session,
    *,
    sweep_at: datetime,
    cutoff: datetime,
    user_id: str | None,
) -> int:
    """Purge LLM-call rows past their window. Submission-linked calls
    anchor on study closure; orphan calls (no submission → no study to
    anchor to) anchor on the call's own timestamp. Returns the count."""
    closed_rows = list(
        session.scalars(
            select(LLMCall)
            .join(Submission, LLMCall.submission_id == Submission.id)
            .join(Study, Submission.study_id == Study.id)
            .where(
                LLMCall.retention_purged_at.is_(None),
                Study.status == StudyStatus.CLOSED,
                Study.closed_at.is_not(None),
                Study.closed_at < cutoff,
            )
        )
    )
    orphan_rows = list(
        session.scalars(
            select(LLMCall).where(
                LLMCall.submission_id.is_(None),
                LLMCall.timestamp < cutoff,
                LLMCall.retention_purged_at.is_(None),
            )
        )
    )
    purged = 0
    for row, anchor in itertools.chain(
        ((r, ANCHOR_STUDY_CLOSED_AT) for r in closed_rows),
        ((r, ANCHOR_AGE) for r in orphan_rows),
    ):
        # LLM blobs are content-deduped by hash. We tombstone the row
        # here but defer physical deletion to storage-side lifecycle
        # rules so a still-referenced hash isn't yanked out from under
        # another row.
        row.retention_purged_at = sweep_at
        record_event(
            event_type="retention.purged",
            user_id=user_id,
            submission_id=row.submission_id,
            payload={
                "kind": "llm_call",
                "llm_call_id": row.id,
                "input_hash": row.input_hash,
                "output_hash": row.output_hash,
                "timestamp": row.timestamp.isoformat(),
                "anchor": anchor,
            },
            session=session,
        )
        purged += 1
    return purged


def run_retention_sweep(
    *,
    now: datetime | None = None,
    user_id: str | None = None,
) -> RetentionSweepReport:
    """Walk past-window rows, delete blobs, tombstone rows.

    Windows are measured from `Study.closed_at` (post-closure, per G4 /
    OHRP), except orphan LLM calls which fall back to age — see the
    module docstring for the full selection semantics.

    `user_id` (the operator triggering the sweep) is attached to each
    `retention.purged` audit row for traceability.
    """
    cfg = get_group(SettingsGroup.RETENTION)
    assert isinstance(cfg, RetentionSettings)

    sweep_at = now or _now()
    doc_cutoff = sweep_at - timedelta(days=cfg.originals_days)
    llm_cutoff = sweep_at - timedelta(days=cfg.llm_blobs_days)

    with SessionLocal() as session:
        documents_purged, blob_delete_failures = _purge_documents(
            session, sweep_at=sweep_at, cutoff=doc_cutoff, user_id=user_id
        )
        llm_calls_purged = _purge_llm_calls(
            session, sweep_at=sweep_at, cutoff=llm_cutoff, user_id=user_id
        )
        feedback_purged = _purge_element_feedback(
            session, sweep_at=sweep_at, cutoff=doc_cutoff, user_id=user_id
        )
        session.commit()

    return RetentionSweepReport(
        documents_purged=documents_purged,
        llm_calls_purged=llm_calls_purged,
        feedback_purged=feedback_purged,
        blob_delete_failures=blob_delete_failures,
        ran_at=sweep_at,
    )
