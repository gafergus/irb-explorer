"""Stage 5 determination workflow.

- :func:`suggest_outcome` — deterministic proposal from the confirmed Stage 4
  findings (any kept major finding or a missing required document ⇒
  ``contingent``; else ``approved``; deferred/disapproved are analyst judgment
  and never auto-suggested).
- :func:`run_determination` — preflight (review complete), compute the
  suggestion, upsert the ``Determination`` draft, activate the determination
  stage.
- :func:`record_decision` — the HITL gate: the analyst sets the outcome +
  rationale; drives the stage transitions (approved → complete + activate
  post-approval; deferred/disapproved → complete + terminal; contingent stays
  applicable for the phased revision loop).

The caller (API layer) owns the commit; this module only flushes.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from attribution import actor_display_name
from audit.log import record_event
from db.models import (
    Determination,
    DeterminationOutcome,
    Finding,
    FindingStatus,
    ReviewCheck,
    Revision,
    StageApplicability,
    StageName,
    Stipulation,
    StipulationAdequacy,
    SubmissionStage,
)
from review.decisions import review_completion_state

# A finding still counts against the submission unless the analyst rejected it.
_KEPT_STATUSES = {
    FindingStatus.ACCEPTED.value,
    FindingStatus.MODIFIED.value,
    FindingStatus.NEEDS_PI_CLARIFICATION.value,
}

_ANALYST_OUTCOMES = {
    DeterminationOutcome.APPROVED.value,
    DeterminationOutcome.CONTINGENT.value,
    DeterminationOutcome.DEFERRED.value,
    DeterminationOutcome.DISAPPROVED.value,
}


class DeterminationError(Exception):
    """Domain error for determination workflow."""


class ReviewNotCompleteError(DeterminationError):
    """Stage 4 review is not complete — the determination gate stays closed."""


class DeterminationAlreadyDecidedError(DeterminationError):
    """The determination already carries an analyst outcome (immutable)."""


class RevisionError(DeterminationError):
    """Invalid revision-loop operation (wrong outcome, missing revision, etc.)."""


def _get_determination(session: Session, submission_id: str) -> Determination:
    det = (
        session.query(Determination)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    if det is None:
        raise DeterminationError("no determination for this submission")
    return det


def suggest_outcome(session: Session, submission_id: str) -> str:
    findings = session.query(Finding).filter_by(submission_id=submission_id).all()
    kept_major = any(
        f.severity == "major" and f.status in _KEPT_STATUSES for f in findings
    )
    rd = (
        session.query(ReviewCheck)
        .filter_by(submission_id=submission_id, check_id="required_docs")
        .one_or_none()
    )
    missing_required = rd is not None and rd.outcome == "missing_required"
    if kept_major or missing_required:
        return DeterminationOutcome.CONTINGENT.value
    return DeterminationOutcome.APPROVED.value


def _stages_by_name(session: Session, submission_id: str) -> dict[str, SubmissionStage]:
    rows = (
        session.query(SubmissionStage).filter_by(submission_id=submission_id).all()
    )
    return {r.stage_name: r for r in rows}


def run_determination(
    session: Session, submission_id: str, *, user_id: str | None = None
) -> Determination:
    comp = review_completion_state(session, submission_id)
    if not comp.complete:
        raise ReviewNotCompleteError(
            f"Stage 4 review is not complete: {comp.checks_missing} check(s) "
            f"missing, {comp.findings_pending} finding(s) still pending "
            "disposition"
        )
    det = (
        session.query(Determination)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    if det is not None and det.outcome is not None:
        return det  # already decided — idempotent

    suggested = suggest_outcome(session, submission_id)
    if det is None:
        det = Determination(submission_id=submission_id, suggested_outcome=suggested)
        session.add(det)
    else:
        det.suggested_outcome = suggested

    stages = _stages_by_name(session, submission_id)
    st = stages.get(StageName.DETERMINATION.value)
    if st is not None and st.applicability == StageApplicability.PENDING.value:
        st.applicability = StageApplicability.APPLICABLE.value
        st.entered_at = datetime.utcnow()
        record_event(
            event_type="stage.applicability_activated",
            submission_id=submission_id,
            user_id=user_id,
            payload={"stage": "determination", "activated_by": "review_complete"},
            session=session,
        )
    record_event(
        event_type="determination.outcome_suggested",
        submission_id=submission_id,
        user_id=user_id,
        payload={"suggested_outcome": suggested},
        session=session,
    )
    session.flush()
    return det


def record_decision(
    session: Session,
    submission_id: str,
    *,
    outcome: str,
    rationale: str | None,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> Determination:
    det = (
        session.query(Determination)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    if det is None:
        raise DeterminationError("run the determination before deciding an outcome")
    if det.outcome is not None:
        raise DeterminationAlreadyDecidedError(
            f"determination already decided ({det.outcome!r}); outcomes are immutable"
        )
    if outcome not in _ANALYST_OUTCOMES:
        raise DeterminationError(
            f"outcome {outcome!r} is not analyst-selectable at Stage 5 "
            "(jurisdictional outcomes come from the Stage 2 short-circuit)"
        )

    now = datetime.utcnow()
    det.outcome = outcome
    det.rationale = rationale
    det.decided_by = user_id_fk
    det.decided_by_name = actor_display_name(session, user_id_fk)
    det.decided_at = now
    record_event(
        event_type="determination.outcome_chosen",
        submission_id=submission_id,
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={"outcome": outcome},
        session=session,
    )
    _apply_stage_transitions(session, submission_id, outcome, user_id, now)
    session.flush()
    return det


def _apply_stage_transitions(
    session: Session, submission_id: str, outcome: str, user_id: str | None, now: datetime
) -> None:
    stages = _stages_by_name(session, submission_id)
    det_stage = stages.get(StageName.DETERMINATION.value)
    post = stages.get(StageName.POST_APPROVAL.value)

    terminal = {
        DeterminationOutcome.APPROVED.value,
        DeterminationOutcome.DEFERRED.value,
        DeterminationOutcome.DISAPPROVED.value,
    }
    if outcome in terminal and det_stage is not None and det_stage.completed_at is None:
        det_stage.completed_at = now

    if outcome == DeterminationOutcome.APPROVED.value:
        if post is not None and post.applicability == StageApplicability.PENDING.value:
            post.applicability = StageApplicability.APPLICABLE.value
            post.entered_at = now
            record_event(
                event_type="stage.applicability_activated",
                submission_id=submission_id,
                user_id=user_id,
                payload={"stage": "post_approval", "activated_by": "approved"},
                session=session,
            )
    elif outcome in (
        DeterminationOutcome.DEFERRED.value,
        DeterminationOutcome.DISAPPROVED.value,
    ):
        if post is not None and post.applicability == StageApplicability.PENDING.value:
            post.applicability = StageApplicability.NOT_APPLICABLE.value
    # contingent: determination stays applicable pending the revision loop


# --- Contingent PI-revision loop -------------------------------------------


def record_revision(
    session: Session,
    submission_id: str,
    *,
    pi_response: str,
    user_id: str | None = None,
) -> Determination:
    """Record a PI resubmission against a Contingent determination.

    Opens a fresh cycle: increments ``revision_cycle`` and resets every
    stipulation's adequacy so the analyst re-judges the response.
    """
    det = _get_determination(session, submission_id)
    if det.outcome != DeterminationOutcome.CONTINGENT.value:
        raise RevisionError("revisions apply only to a contingent determination")
    if not (pi_response or "").strip():
        raise RevisionError("the PI response cannot be empty")
    det.revision_cycle += 1
    session.add(
        Revision(
            determination_id=det.id,
            cycle=det.revision_cycle,
            pi_response=pi_response.strip(),
        )
    )
    for stip in det.stipulations:
        stip.adequacy = None
        stip.adequacy_decided_at = None
        stip.adequacy_by = None
        stip.adequacy_by_name = None
    record_event(
        event_type="determination.revision_received",
        submission_id=submission_id,
        user_id=user_id,
        payload={"cycle": det.revision_cycle},
        session=session,
    )
    session.flush()
    return det


def mark_stipulation_adequacy(
    session: Session,
    submission_id: str,
    *,
    stipulation_id: str,
    adequacy: str,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> Determination:
    det = _get_determination(session, submission_id)
    if adequacy not in {a.value for a in StipulationAdequacy}:
        raise RevisionError(f"invalid adequacy {adequacy!r}")
    if not det.revisions:
        raise RevisionError("record the PI revision before judging stipulations")
    stip = session.get(Stipulation, stipulation_id)
    if stip is None or stip.determination_id != det.id:
        raise RevisionError("stipulation not found for this submission")
    stip.adequacy = adequacy
    stip.adequacy_decided_at = datetime.utcnow()
    stip.adequacy_by = user_id_fk
    stip.adequacy_by_name = actor_display_name(session, user_id_fk)
    record_event(
        event_type="determination.stipulation_adequacy",
        submission_id=submission_id,
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={"stipulation_seq": stip.seq, "adequacy": adequacy},
        session=session,
    )
    session.flush()
    return det


def all_stipulations_adequate(det: Determination) -> bool:
    return bool(det.stipulations) and all(
        s.adequacy == StipulationAdequacy.ADEQUATE.value for s in det.stipulations
    )


def finalize_after_revision(
    session: Session,
    submission_id: str,
    *,
    outcome: str,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> Determination:
    """Resolve a Contingent determination after the PI's revision.

    ``approved`` requires every stipulation marked adequate; ``deferred`` /
    ``disapproved`` are allowed escalations. This is the one sanctioned
    ``contingent → *`` transition (the initial outcome is otherwise immutable).
    """
    det = _get_determination(session, submission_id)
    if det.outcome != DeterminationOutcome.CONTINGENT.value:
        raise RevisionError("only a contingent determination can be finalized")
    if not det.revisions:
        raise RevisionError("no PI revision has been recorded")
    allowed = {
        DeterminationOutcome.APPROVED.value,
        DeterminationOutcome.DEFERRED.value,
        DeterminationOutcome.DISAPPROVED.value,
    }
    if outcome not in allowed:
        raise RevisionError(f"cannot finalize a contingent determination as {outcome!r}")
    if outcome == DeterminationOutcome.APPROVED.value and not all_stipulations_adequate(det):
        raise RevisionError(
            "all stipulations must be marked adequate before final approval"
        )

    now = datetime.utcnow()
    det.outcome = outcome
    det.decided_by = user_id_fk
    det.decided_by_name = actor_display_name(session, user_id_fk)
    det.decided_at = now
    record_event(
        event_type="determination.finalized",
        submission_id=submission_id,
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={"outcome": outcome, "cycle": det.revision_cycle},
        session=session,
    )
    _apply_stage_transitions(session, submission_id, outcome, user_id, now)
    session.flush()
    return det
