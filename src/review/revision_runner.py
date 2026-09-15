"""Re-review a PI response inside Stage 5.

SME round two, item 3 (2026-09-14): "at stage 5, once a determination letter
is issued, the analyst should have the option to close the study, OR to push
through a response from a PI — if an analyst wants VIA to review the response
from the PI, he/she should be able to do that."

The contingent revision loop already existed (`determination/workflow.py`):
a revision is recorded, the analyst marks each stipulation adequate or not,
and `finalize_after_revision` approves once every one is adequate. What was
missing is the model's half — reading the response and saying which
stipulations it appears to have answered. That is this runner.

**Only the checks that produced the open stipulations are re-run.** A
stipulation came from a Stage 4 finding, which came from a check; that check
is the question the PI was asked to answer, so it is the one to ask again.
Walking stipulation → finding → check (`checks_for_open_stipulations`) is
what keeps this from being a second full review: a PI who answered two
stipulations gets two checks re-run, not eight. A stipulation the analyst
typed from nothing traces to no check and gets no proposal; the analyst
judges it by hand, as before.

**Against the current documents plus the response.** `assemble_submission_text`
reads every readable document on the submission, and the response documents
are documents of the submission (`Document.revision_id`), labelled in the
prompt as `PI response, cycle N` so the model can tell a revised consent
form from the one it revises.

**`bypass_cache=True`, always.** This is a deliberate re-ask on new material.
The text differs from the Stage 4 prompt anyway (the response is in it), so
the hash is new and a bypass rarely finds anything to bypass — but a second
re-review of the same revision must re-ask rather than replay, because the
button says "review", and `llm.cache_bypassed` is how the trail records
that it did.

**Results are a second set, linked to the revision.** `ReviewCheck` and
`Finding` rows carry `revision_id`; the Stage 4 rows are never touched, the
review's completion never moves, and the suggested outcome never changes.
`review/runner.py`'s `_run_one_check` does the work with `revision_id` set —
one implementation of a check, two places it is called from.

**Adequacy is proposed, never marked.** For each open stipulation whose
check now passes, `proposed_adequacy` is `adequate`; otherwise `inadequate`.
That is a column beside `adequacy`, not `adequacy`: only the analyst writes
that, through `mark_stipulation_adequacy`, and `finalize_after_revision`
reads nothing else. Hard constraint 3 — no automated determination — is not
relaxed by making the analyst's decision easier to make.

**Progress and the claim.** Same shape as the Stage 4 runner:
`progress.begin(PROGRESS_STAGE, submission_id)` is taken by the endpoint
under one lock so a double click gets a 409, and released here in a
`finally` so a failed run does not lock the submission out of being
re-reviewed.

Public contract: `run_revision_review` raises ONLY `RevisionReviewError`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, cast

from sqlalchemy.orm import Session

import run_progress as progress
from audit.log import record_event
from corpus.loader import current_corpus_version
from db.models import (
    Determination,
    DeterminationOutcome,
    Document,
    Finding,
    ReviewCheck,
    ReviewOutcome,
    Revision,
    Stipulation,
    StipulationAdequacy,
    Submission,
)
from db.session import SessionLocal
from determination.workflow import (
    checks_for_open_stipulations,
    propose_stipulation_adequacy,
)
from llm.prompts.check_shared import CHECK_PROMPTS
from llm.providers import Provider, ProviderName
from review.constants import REQUIRED_DOCS_CHECK_ID
from review.runner import _run_one_check, _run_required_docs_check
from settings.models import LLMSettings, StyleSettings
from settings.store import SettingsGroup, get_group
from submission_text import (
    READABLE_DEID_STATUS,
    assemble_submission_text,
    readable_document_kinds,
)
from telemetry.catalog import load_catalog

log = logging.getLogger(__name__)

#: Progress key. Keyed by submission, like the Stage 4 runner: one re-review
#: at a time per submission, which is also what stops two clicks doubling
#: the spend. Only the latest revision can be re-reviewed (the endpoint
#: enforces it), so "the submission's re-review" names one thing.
PROGRESS_STAGE = "revision_review"

#: A check outcome that answers its stipulation. `not_applicable` counts: a
#: criterion the model now finds does not apply is not a deficiency.
_ANSWERED_OUTCOMES: frozenset[str] = frozenset(
    {ReviewOutcome.PASS.value, ReviewOutcome.NOT_APPLICABLE.value}
)
#: The deterministic check's own vocabulary — `missing_conditional` is
#: advisory at Stage 4 and stays so here.
_ANSWERED_REQUIRED_DOCS: frozenset[str] = frozenset({"complete", "missing_conditional"})


class RevisionReviewError(Exception):
    """The re-review could not run or did not complete. The only exception
    this module raises."""


def run_revision_review(
    submission_id: str,
    revision_id: str,
    *,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> None:
    """Re-run the originating checks against the response and propose
    adequacy per open stipulation. Owns its sessions; see the module
    docstring for what it will and will not touch."""
    with SessionLocal() as session:
        if session.get(Submission, submission_id) is None:
            # No FK to hang the failure event on; record it unattributed.
            _record_run_failed(None, revision_id, f"submission {submission_id} not found")
            raise RevisionReviewError(f"submission {submission_id} not found")
    try:
        with SessionLocal() as session:
            by_check = _preflight(session, submission_id, revision_id)
            submission_text = assemble_submission_text(session, submission_id)
            review_type = cast(
                str, session.get(Submission, submission_id).triage_classification
            )
            attached_kinds = readable_document_kinds(session, submission_id)
            # Stipulation ids and seqs survive the session; the rows do not.
            stips_by_check = {
                check_id: [(s.id, s.seq) for s in stips]
                for check_id, stips in by_check.items()
            }

        outcomes = _rerun_checks(
            submission_id=submission_id,
            revision_id=revision_id,
            check_ids=list(stips_by_check),
            submission_text=submission_text,
            review_type=review_type,
            attached_kinds=attached_kinds,
            provider_factory=provider_factory,
        )
        failed = [c for c in stips_by_check if c not in outcomes]

        with SessionLocal() as session:
            for check_id, outcome in outcomes.items():
                for stip_id, _seq in stips_by_check[check_id]:
                    stip = cast(Stipulation, session.get(Stipulation, stip_id))
                    propose_stipulation_adequacy(
                        session,
                        submission_id,
                        stipulation=stip,
                        check_id=check_id,
                        check_outcome=outcome,
                        proposed=_proposal_for(check_id, outcome),
                        revision_id=revision_id,
                    )
            findings_produced = (
                session.query(Finding).filter_by(revision_id=revision_id).count()
            )
            record_event(
                event_type="review.revision_reviewed",
                submission_id=submission_id,
                payload={
                    "revision_id": revision_id,
                    "checks_rerun": sorted(outcomes),
                    "findings_produced": findings_produced,
                },
                session=session,
            )
            session.commit()

        if failed:
            raise RevisionReviewError(
                f"re-review of revision {revision_id}: {len(failed)} check(s) "
                f"failed: {', '.join(failed)}"
            )
    except RevisionReviewError as exc:
        _record_run_failed(submission_id, revision_id, str(exc))
        raise
    except Exception as exc:
        _record_run_failed(submission_id, revision_id, str(exc))
        raise RevisionReviewError(str(exc)) from exc


def run_revision_review_and_release(
    submission_id: str,
    revision_id: str,
    *,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> None:
    """BackgroundTask entrypoint: run, then release the claim in a `finally`.

    The endpoint takes the claim before queueing; a run that raised is a run
    that is no longer happening, and a claim left behind would turn one
    provider failure into a permanent refusal to re-review.
    """
    try:
        run_revision_review(
            submission_id, revision_id, provider_factory=provider_factory
        )
    finally:
        progress.end(PROGRESS_STAGE, submission_id)


# --- pieces -----------------------------------------------------------------


def _preflight(
    session: Session, submission_id: str, revision_id: str
) -> dict[str, list[Stipulation]]:
    """Refuse what cannot be re-reviewed; return the checks to re-run."""
    det = (
        session.query(Determination).filter_by(submission_id=submission_id).one_or_none()
    )
    if det is None or det.outcome != DeterminationOutcome.CONTINGENT.value:
        raise RevisionReviewError("only a contingent determination has a response to review")
    revision = session.get(Revision, revision_id)
    if revision is None or revision.determination_id != det.id:
        raise RevisionReviewError("revision not found for this submission")
    if revision.cycle != det.revision_cycle:
        raise RevisionReviewError(
            f"revision cycle {revision.cycle} is closed; only the latest cycle "
            f"({det.revision_cycle}) can be re-reviewed"
        )
    readable = (
        session.query(Document)
        .filter_by(revision_id=revision_id, deid_status=READABLE_DEID_STATUS)
        .filter(Document.removed_at.is_(None))
        .count()
    )
    if readable == 0:
        raise RevisionReviewError(
            "this revision has no readable response document — upload the "
            "PI's response, and wait for it to be parsed and de-identified"
        )
    by_check = checks_for_open_stipulations(session, det)
    if not by_check:
        raise RevisionReviewError(
            "no open stipulation traces to a review check; nothing to re-run"
        )
    unknown = [c for c in by_check if c not in CHECK_PROMPTS and c != REQUIRED_DOCS_CHECK_ID]
    if unknown:
        raise RevisionReviewError(f"unknown originating check(s): {', '.join(unknown)}")
    return by_check


def _rerun_checks(
    *,
    submission_id: str,
    revision_id: str,
    check_ids: list[str],
    submission_text: str,
    review_type: str,
    attached_kinds: list[str],
    provider_factory: Callable[[ProviderName], Provider] | None,
) -> dict[str, str]:
    """Run each check against the response; return `check_id -> outcome` for
    the ones that produced a row. A check that failed is simply absent."""
    corpus_version = current_corpus_version()
    llm_settings = cast(LLMSettings, get_group(SettingsGroup.LLM))
    style_settings = cast(StyleSettings, get_group(SettingsGroup.STYLE))
    catalog_version = load_catalog().version

    outcomes: dict[str, str] = {}
    for check_id in check_ids:
        progress.step(PROGRESS_STAGE, submission_id, check_id)
        if check_id == REQUIRED_DOCS_CHECK_ID:
            outcomes[check_id] = _run_required_docs_check(
                submission_id=submission_id,
                review_type=review_type,
                attached_kinds=attached_kinds,
                catalog_version=catalog_version,
                revision_id=revision_id,
            )
            continue
        ok = _run_one_check(
            submission_id=submission_id,
            check_id=check_id,
            submission_text=submission_text,
            corpus_version=corpus_version,
            review_type=review_type,
            llm_settings=llm_settings,
            style_settings=style_settings,
            catalog_version=catalog_version,
            provider_factory=provider_factory,
            revision_id=revision_id,
            bypass_cache=True,
        )
        if ok:
            outcomes[check_id] = _recorded_outcome(submission_id, check_id, revision_id)
    return outcomes


def _recorded_outcome(submission_id: str, check_id: str, revision_id: str) -> str:
    with SessionLocal() as session:
        row = (
            session.query(ReviewCheck)
            .filter_by(
                submission_id=submission_id, check_id=check_id, revision_id=revision_id
            )
            .one()
        )
        return row.outcome


def _proposal_for(check_id: str, outcome: str) -> str:
    answered = (
        outcome in _ANSWERED_REQUIRED_DOCS
        if check_id == REQUIRED_DOCS_CHECK_ID
        else outcome in _ANSWERED_OUTCOMES
    )
    return (
        StipulationAdequacy.ADEQUATE.value
        if answered
        else StipulationAdequacy.INADEQUATE.value
    )


def _record_run_failed(submission_id: str | None, revision_id: str, error: str) -> None:
    payload: dict[str, Any] = {"error": error[:500], "revision_id": revision_id}
    with SessionLocal() as session:
        record_event(
            event_type="review.run_failed",
            submission_id=submission_id,
            payload=payload,
            session=session,
        )
        session.commit()


__all__ = [
    "PROGRESS_STAGE",
    "RevisionReviewError",
    "run_revision_review",
    "run_revision_review_and_release",
]
