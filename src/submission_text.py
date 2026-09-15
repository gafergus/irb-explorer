"""Shared submission-text assembly for LLM stage runners.

Stage 2 (jurisdictional gates) and Stage 3 (triage classification) both
prompt against the concatenated de-identified text of a submission's
documents. This module is the single home for that assembly logic so the
two runners cannot drift: document ordering, the document-kind headers,
the deid-blob reading, and the text-budget truncation all live here.

Raises ``SubmissionTextError`` on any failure; stage runners wrap it in
their own error type (e.g. ``GateRunnerError``, ``TriageRunnerError``) to
preserve their public APIs.
"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from db.models import DeidStatus, Document, Revision
from ingest.storage import read_text

log = logging.getLogger(__name__)

# ~100k tokens; truncate assembled submission text at this byte limit.
MAX_SUBMISSION_TEXT_CHARS = 400_000


#: The only `deid_status` whose text `assemble_submission_text` will read. Any
#: other value means the document's text is not in front of the model --
#: `failed` and `running` because there is no redacted blob, and
#: `needs_human_review` because the redaction is not trusted yet.
READABLE_DEID_STATUS = DeidStatus.DONE.value


def readable_document_kinds(session: Session, submission_id: str) -> list[str]:
    """The document kinds a review can actually claim coverage from.

    The third read path, beside `assemble_submission_text` (what the model is
    given) and the requirements gaps (what the analyst is told is missing).
    All three have to answer the same question the same way: a review that
    reports a protocol as present while the model never saw a word of it is
    claiming coverage it does not have.

    Two ways a document can be attached and unreadable, and they must be
    treated alike:

    * **Removed.** An analyst took it off the study. Already covered.
    * **Not de-identified.** De-identification failed, is still running, or is
      held for human review. Found 2026-09-10, when a 1,118,934-character
      protocol exceeded spaCy's limit: the document was excluded from the
      review text and still counted as attached, so the one check that could
      have told the analyst reported it present.

    Counting either as present is the same bug, so there is one filter.
    """
    return [
        kind
        for (kind,) in session.query(Document.kind)
        .filter(Document.submission_id == submission_id)
        .filter(Document.removed_at.is_(None))
        .filter(Document.deid_status == READABLE_DEID_STATUS)
        .all()
    ]


class SubmissionTextError(Exception):
    """Raised when a submission's de-identified text cannot be assembled."""


def _revision_cycles(session: Session, documents: list[Document]) -> dict[str, int]:
    """`revision_id -> cycle` for the PI-response documents among `documents`."""
    ids = {d.revision_id for d in documents if d.revision_id}
    if not ids:
        return {}
    return {
        rev_id: cycle
        for rev_id, cycle in session.query(Revision.id, Revision.cycle)
        .filter(Revision.id.in_(ids))
        .all()
    }


def assemble_submission_text(session: Session, submission_id: str) -> str:
    """Concatenate the de-identified text of every `deid_status == done`
    document on the submission, with document-kind headers.

    Reads each document's `deidentified_path` blob (JSON written by
    `pipeline.deidentify_document_task`) and extracts `redacted_text`.
    Raises `SubmissionTextError` when no de-identified document exists.
    """
    documents = (
        session.query(Document)
        .filter_by(submission_id=submission_id, deid_status=DeidStatus.DONE.value)
        # A removed document is out of everything the product reads. This is
        # the first of the three read paths that have to move together — the
        # others are the required-docs check (review/runner.py) and the
        # document-requirements gaps (api/triage.py). If they diverged, a
        # review could report a document as present while the model could not
        # see a word of it.
        .filter(Document.removed_at.is_(None))
        .order_by(Document.created_at, Document.id)
        .all()
    )
    # How many documents of each kind, so a header can say "1 of 2" only where
    # there is a second one to distinguish it from.
    kind_totals: dict[str, int] = {}
    for doc in documents:
        kind_totals[doc.kind] = kind_totals.get(doc.kind, 0) + 1
    kind_seen: dict[str, int] = {}
    revision_cycles = _revision_cycles(session, documents)

    parts: list[str] = []
    skipped_pathless = 0
    for doc in documents:
        if not doc.deidentified_path:
            log.warning(
                "document %s on submission %s has deid_status=done but no "
                "deidentified_path — skipping",
                doc.id,
                submission_id,
            )
            skipped_pathless += 1
            continue
        try:
            blob = json.loads(read_text(doc.deidentified_path))
        except Exception as exc:
            raise SubmissionTextError(
                f"de-identified blob unreadable for document {doc.id}: {exc}"
            ) from exc
        # The KIND, never the filename.
        #
        # A filename is not de-identified anywhere -- it is whatever the
        # uploader typed -- so `Smith_Jane_MRN4471822.pdf` went to the provider
        # having walked past the entire redaction pipeline. `audit.redact`
        # already classifies `filename` as PII; this path disagreed with it.
        #
        # It also broke the product's determinism guarantee. The gateway keys a
        # recorded answer on a hash of the whole rendered prompt, so a filename
        # in the prompt meant re-uploading the same study under a different
        # name missed the cache and re-asked the model -- same decisions, new
        # prose. Reported from a real install 2026-09-13.
        #
        # Kind is what the model actually needs: a fixed vocabulary that says
        # what it is reading, with no identity in it.
        kind_seen[doc.kind] = kind_seen.get(doc.kind, 0) + 1
        label = doc.kind
        if kind_totals[doc.kind] > 1:
            label = f"{doc.kind} ({kind_seen[doc.kind]} of {kind_totals[doc.kind]})"
        # A document the PI sent in response to a contingent determination is
        # read beside the originals, and the model is told which is which --
        # a revised consent form next to the one it revises is otherwise two
        # consent forms that disagree. The cycle number, never the revision
        # id: the label is in the prompt hash and an id would make the same
        # response text hash differently per install.
        if doc.revision_id in revision_cycles:
            label = f"{label} — PI response, cycle {revision_cycles[doc.revision_id]}"
        parts.append(f"=== {label} ===\n\n{blob['redacted_text']}")
    if not parts:
        if skipped_pathless:
            # All deid_status=done docs were pathless — give a specific message.
            raise SubmissionTextError(
                f"submission {submission_id} has {skipped_pathless} de-identified "
                "document(s) with deid_status=done but none have a deidentified_path"
            )
        raise SubmissionTextError(
            f"submission {submission_id} has no de-identified documents — "
            "stage runners need de-identified text to run"
        )

    assembled = "\n\n".join(parts)

    # Text budget: truncate at a document boundary where possible.
    # OPEN: real chunking strategy for oversize submissions (R5 shares this problem)
    if len(assembled) > MAX_SUBMISSION_TEXT_CHARS:
        original_size = len(assembled)
        # Walk backwards from the limit to find the last document boundary.
        cutoff = assembled.rfind("\n\n===", 0, MAX_SUBMISSION_TEXT_CHARS)
        if cutoff <= 0:
            cutoff = MAX_SUBMISSION_TEXT_CHARS
        assembled = (
            assembled[:cutoff]
            + "\n\n=== TRUNCATED: submission text exceeded budget ==="
        )
        log.warning(
            "submission %s: assembled text %d chars exceeds budget %d; "
            "truncated at char %d",
            submission_id,
            original_size,
            MAX_SUBMISSION_TEXT_CHARS,
            cutoff,
        )

    return assembled
