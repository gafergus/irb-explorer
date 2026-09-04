"""Stage 3 analyst triage decision (R4 Task 4).

`decide_triage` is the single HITL chokepoint for triage classification:
the analyst accepts the LLM-proposed review type or modifies it to a
different one. A confirmed triage (`Submission.triage_confirmed_at` set)
is **immutable** — there is no carve-out: re-classification after
confirmation is an R7 amendment concern, not a re-decision here.

Semantics encoded here (design.md §3.3 constraint 3 + §21.9):

- **Action/review_type coherence.** `accept` requires the review type to
  match the LLM-proposed type; `modify` requires it to differ.
- **reason_code.** Required for `modify` (catalog-validated), optional
  for `accept` (the row stores NULL; the dispositioned signal defaults to
  `analyst_judgment`).
- **Two events, never merged.** `triage.classified` records the workflow
  fact; `signal.suggestion_dispositioned` records the content-free
  suggestion disposition (design.md §21.9).
- **Stage transitions.** Confirming triage completes the triage stage and
  activates the review stage (`stage.applicability_activated` recorded —
  CLAUDE.md convention: every applicability flip is audit-logged).
  `entered_at` on the review stage is the Stage 4 runner's job (R5).
- **Sessions.** The caller owns the commit (the API layer commits); this
  module only flushes so returned objects carry fresh state.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from attribution import actor_display_name
from audit.log import record_event
from db.models import (
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
    TriageAction,
    TriageClassification,
)
from telemetry.catalog import load_catalog
from telemetry.emit import emit_suggestion_dispositioned
from telemetry.models import DispositionAction, SuggestionDispositioned
from triage.document_requirements import REVIEW_TYPES
from triage.runner import TRIAGE_SUGGESTION_ID


class TriageDecisionError(Exception):
    """Domain error for triage decisions (validation-type — 422 at the API)."""


class TriageNotRunError(TriageDecisionError):
    """No classification row yet — run triage before deciding
    (404 at the API layer)."""


class TriageAlreadyConfirmedError(TriageDecisionError):
    """Triage is already analyst-confirmed (409 at the API layer)."""


#: Default reason code for the dispositioned signal when the analyst accepts
#: without giving a reason (the row itself stores NULL in that case).
_DEFAULT_ACCEPT_REASON = "analyst_judgment"


def decide_triage(
    session: Session,
    *,
    submission_id: str,
    action: TriageAction,
    review_type: str,
    reason_code: str | None,
    user_id: str | None,
    user_id_fk: str | None = None,
) -> TriageClassification:
    """Record the analyst's HITL decision on the triage classification.

    Validates (in order): a classification row exists (`TriageNotRunError`);
    the submission's triage is not already confirmed
    (`TriageAlreadyConfirmedError` — confirmed triage is immutable, no
    carve-out: re-classification post-confirmation is an R7 amendment
    concern); `review_type` is one of the seven `REVIEW_TYPES`;
    action/review_type coherence; reason_code presence + catalog
    membership. Then updates the row's `analyst_*` fields, stamps
    `Submission.triage_classification` + `triage_confirmed_at`, records
    the `triage.classified` audit event, emits the
    `signal.suggestion_dispositioned` event, completes the triage stage,
    and activates the review stage.

    `user_id` rides the audit events (free-form actor string);
    `user_id_fk` is the `users.id` stored on the classification row, beside
    the display-name snapshot taken here (see attribution.py).

    The caller owns the commit — this function only flushes, so the
    returned `TriageClassification` carries fresh state but nothing is
    durable until the caller commits.
    """
    row = (
        session.query(TriageClassification)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    if row is None:
        raise TriageNotRunError(
            f"triage has not been run for submission {submission_id}; "
            "run the triage classifier before deciding"
        )
    submission = session.get(Submission, submission_id)
    if submission is not None and submission.triage_confirmed_at is not None:
        raise TriageAlreadyConfirmedError(
            f"triage for submission {submission_id} was already confirmed at "
            f"{submission.triage_confirmed_at} "
            f"({row.analyst_action!r} -> {row.analyst_review_type!r}); "
            "confirmed triage is immutable"
        )
    if review_type not in REVIEW_TYPES:
        raise TriageDecisionError(
            f"review_type {review_type!r} is not a valid review type; "
            f"expected one of {REVIEW_TYPES}"
        )
    _validate_coherence(row, action=action, review_type=review_type)
    _validate_reason_code(action=action, reason_code=reason_code)

    now = datetime.utcnow()
    row.analyst_review_type = review_type
    row.analyst_action = action.value
    row.analyst_reason_code = reason_code
    row.analyst_user_id = user_id_fk
    row.analyst_user_name = actor_display_name(session, user_id_fk)
    row.analyst_decided_at = now

    if submission is not None:
        submission.triage_classification = review_type
        submission.triage_confirmed_at = now

    record_event(
        event_type="triage.classified",
        submission_id=submission_id,
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={
            "review_type": review_type,
            "proposed_review_type": row.proposed_review_type,
            "action": action.value,
            "reason_code": reason_code,
            "subpart_b": row.subpart_b,
            "subpart_c": row.subpart_c,
            "subpart_d": row.subpart_d,
        },
        session=session,
    )

    latency_ms: int | None = None
    if row.created_at is not None:
        latency_ms = max(0, int((now - row.created_at).total_seconds() * 1000))
    emit_suggestion_dispositioned(
        session,
        submission_id=submission_id,
        user_id=user_id,
        event=SuggestionDispositioned(
            suggestion_id=TRIAGE_SUGGESTION_ID,
            suggestion_version=load_catalog().version,
            action=DispositionAction(action.value),
            reason_code=reason_code or _DEFAULT_ACCEPT_REASON,
            latency_to_action_ms=latency_ms,
        ),
    )

    _complete_triage_and_activate_review(
        session, submission_id=submission_id, user_id=user_id, now=now
    )

    session.flush()
    return row


def _validate_coherence(
    row: TriageClassification,
    *,
    action: TriageAction,
    review_type: str,
) -> None:
    """Enforce action/review_type coherence against the proposed type."""
    if action is TriageAction.ACCEPT and review_type != row.proposed_review_type:
        raise TriageDecisionError(
            f"accept requires the review_type to match the proposed type "
            f"{row.proposed_review_type!r}; got {review_type!r} "
            "— use action 'modify' to disagree"
        )
    if action is TriageAction.MODIFY and review_type == row.proposed_review_type:
        raise TriageDecisionError(
            f"modify requires a review_type different from the proposed type "
            f"{row.proposed_review_type!r}; got {review_type!r} "
            "— use action 'accept' to agree"
        )


def _validate_reason_code(
    *, action: TriageAction, reason_code: str | None
) -> None:
    """reason_code is required for modify, optional for accept; when
    provided it must be a catalog reason code.

    # OPEN: SME asks B3 — free-text note deliberately not accepted; the
    # reason vocabulary is the SME-owned catalog list, nothing else.
    """
    if reason_code is None:
        if action is TriageAction.MODIFY:
            raise TriageDecisionError(
                f"reason_code is required for action {action.value!r}"
            )
        return
    catalog_codes = load_catalog().reason_codes
    if reason_code not in catalog_codes:
        raise TriageDecisionError(
            f"reason_code {reason_code!r} is not in the suggestion catalog; "
            f"allowed codes: {sorted(catalog_codes)}"
        )


def _complete_triage_and_activate_review(
    session: Session,
    *,
    submission_id: str,
    user_id: str | None,
    now: datetime,
) -> None:
    """Complete the triage stage and flip the review stage to applicable.

    The review stage's `entered_at` is the Stage 4 runner's job (R5) —
    activation sets applicability only, mirroring how the jurisdictional
    completion activates triage.
    """
    rows = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission_id)
        .all()
    )
    by_name = {r.stage_name: r for r in rows}
    triage = by_name.get(StageName.TRIAGE.value)
    if triage is not None and triage.completed_at is None:
        triage.completed_at = now
    review = by_name.get(StageName.REVIEW.value)
    if review is not None:
        review.applicability = StageApplicability.APPLICABLE.value
        record_event(
            event_type="stage.applicability_activated",
            submission_id=submission_id,
            user_id=user_id,
            payload={
                "stage": StageName.REVIEW.value,
                "activated_by": "triage_confirmed",
            },
            session=session,
        )
    session.flush()
