"""Stage 5 determination workflow.

- :func:`suggest_outcome` — deterministic proposal from the confirmed Stage 4
  findings (any kept major finding or a missing required document ⇒
  ``contingent``; else ``approved``; deferred/disapproved are analyst judgment
  and never auto-suggested).
- :func:`run_determination` — preflight (review complete), compute the
  suggestion, upsert the ``Determination`` draft, activate the determination
  stage.
- :func:`record_decision` — the HITL gate: the analyst sets the outcome +
  rationale; drives the stage transitions (approved / deferred / disapproved
  → the determination stage completes; contingent stays applicable for the
  revision loop).
- The contingent revision loop: :func:`record_revision` opens a cycle;
  :func:`mark_stipulation_adequacy` is the analyst's call per stipulation;
  :func:`finalize_after_revision` is the one sanctioned ``contingent → *``
  transition. Since 2026-09-14 (SME round two, item 3) a revision may carry
  the PI's own documents and be re-reviewed by the model —
  ``review.revision_runner`` — which writes a *proposal* per stipulation
  (:func:`propose_stipulation_adequacy`) that the analyst confirms through
  the same ``mark_stipulation_adequacy``. Nothing here marks adequacy on the
  model's say-so.

Stage 5 is the last stage. Stage 6 (post-approval) was retired by migration
0039 — decision D2, 2026-09-14 — so a terminal outcome completes the stage
and the analyst closes the study or records a PI response; there is no
further stage to activate.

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
    RevisionKind,
    StageApplicability,
    StageName,
    Stipulation,
    StipulationAdequacy,
    Study,
    StudyStatus,
    Submission,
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


class StudyClosedError(DeterminationError):
    """The study is closed, and a closed study is done.

    Closure starts the OHRP retention clock (45 CFR 46.115(b), SME answer
    G4). A determination that moves after it makes the closed record say
    something it did not say when the clock started -- functional test W6
    (2026-09-15) finalized a contingent determination as approved after
    `study.closed`, and nothing refused. There is no reopen today; the
    message says so, because an analyst who closed the wrong study should
    learn their options from the refusal.
    """


def require_open_study(session: Session, submission_id: str) -> Study:
    """The submission's study, or ``StudyClosedError`` if it is closed.

    Called by every Stage 5 write that moves the determination -- and by
    the routes that queue work against one, so a re-review is refused
    before anything is claimed or a model is called.
    """
    sub = session.get(Submission, submission_id)
    study = session.get(Study, sub.study_id) if sub else None
    if study is None:
        raise DeterminationError("no study for this submission")
    if study.status == StudyStatus.CLOSED:
        raise StudyClosedError(
            f"study {study.id} is closed; a closed study is done and its "
            "determination cannot change. There is no reopen -- closure "
            "starts the retention clock and is final."
        )
    return study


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
    # Stage 4 rows only (`revision_id IS NULL`): a re-review of a PI response
    # writes its own set beside these and must not move the suggestion.
    findings = (
        session.query(Finding)
        .filter_by(submission_id=submission_id, revision_id=None)
        .all()
    )
    kept_major = any(
        f.severity == "major" and f.status in _KEPT_STATUSES for f in findings
    )
    rd = (
        session.query(ReviewCheck)
        .filter_by(
            submission_id=submission_id, check_id="required_docs", revision_id=None
        )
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
    _apply_stage_transitions(session, submission_id, outcome, now)
    session.flush()
    return det


def _apply_stage_transitions(
    session: Session, submission_id: str, outcome: str, now: datetime
) -> None:
    """A terminal outcome completes the determination stage — the last one.

    Contingent leaves it open for the revision loop. Nothing is activated
    downstream, because there is no downstream (decision D2, 2026-09-14).
    """
    det_stage = _stages_by_name(session, submission_id).get(
        StageName.DETERMINATION.value
    )
    terminal = {
        DeterminationOutcome.APPROVED.value,
        DeterminationOutcome.DEFERRED.value,
        DeterminationOutcome.DISAPPROVED.value,
    }
    if outcome in terminal and det_stage is not None and det_stage.completed_at is None:
        det_stage.completed_at = now


# --- Contingent PI-revision loop -------------------------------------------


def record_revision(
    session: Session,
    submission_id: str,
    *,
    pi_response: str,
    kind: str = RevisionKind.RESUBMISSION.value,
    user_id: str | None = None,
) -> Determination:
    """Record a PI resubmission against a Contingent determination.

    Opens a fresh cycle: increments ``revision_cycle`` and resets every
    stipulation's adequacy — and any proposal the last re-review wrote — so
    the analyst re-judges the response. ``kind`` says how the response
    arrived (`RevisionKind`); a ``pi_response`` revision is the one the
    model can re-review, once its documents are attached and readable.
    """
    require_open_study(session, submission_id)
    det = _get_determination(session, submission_id)
    if det.outcome != DeterminationOutcome.CONTINGENT.value:
        raise RevisionError("revisions apply only to a contingent determination")
    if not (pi_response or "").strip():
        raise RevisionError("the PI response cannot be empty")
    if kind not in {k.value for k in RevisionKind}:
        raise RevisionError(f"invalid revision kind {kind!r}")
    det.revision_cycle += 1
    session.add(
        Revision(
            determination_id=det.id,
            cycle=det.revision_cycle,
            pi_response=pi_response.strip(),
            kind=kind,
        )
    )
    for stip in det.stipulations:
        stip.adequacy = None
        stip.adequacy_decided_at = None
        stip.adequacy_by = None
        stip.adequacy_by_name = None
        stip.proposed_adequacy = None
        stip.proposed_from_check_id = None
        stip.proposed_check_outcome = None
        stip.proposed_at = None
    record_event(
        event_type="determination.revision_received",
        submission_id=submission_id,
        user_id=user_id,
        payload={"cycle": det.revision_cycle, "kind": kind},
        session=session,
    )
    session.flush()
    return det


def latest_revision(det: Determination) -> Revision | None:
    """The open cycle — the only one a re-review or an adequacy call is about."""
    if not det.revisions:
        return None
    return max(det.revisions, key=lambda r: r.cycle)


def open_stipulations(det: Determination) -> list[Stipulation]:
    """Stipulations the analyst has not yet marked adequate this cycle."""
    return [
        s
        for s in sorted(det.stipulations, key=lambda s: s.seq)
        if s.adequacy != StipulationAdequacy.ADEQUATE.value
    ]


def originating_check_id(session: Session, stip: Stipulation) -> str | None:
    """Walk stipulation → finding → check_id.

    The stored ``source_check_id`` wins; failing that, the finding it was
    drafted from says which check produced it. ``None`` means the analyst
    typed this stipulation from nothing and no check can speak to it — the
    re-review proposes nothing for it and the analyst judges it by hand.
    """
    if stip.source_check_id:
        return stip.source_check_id
    if stip.source_finding_id:
        finding = session.get(Finding, stip.source_finding_id)
        if finding is not None:
            return finding.check_id
    return None


def checks_for_open_stipulations(
    session: Session, det: Determination
) -> dict[str, list[Stipulation]]:
    """Which checks a re-review must re-run, and which stipulations each one
    speaks to. Ordered by first appearance (stipulation ``seq``)."""
    by_check: dict[str, list[Stipulation]] = {}
    for stip in open_stipulations(det):
        check_id = originating_check_id(session, stip)
        if check_id is None:
            continue
        by_check.setdefault(check_id, []).append(stip)
    return by_check


def propose_stipulation_adequacy(
    session: Session,
    submission_id: str,
    *,
    stipulation: Stipulation,
    check_id: str,
    check_outcome: str,
    proposed: str,
    revision_id: str,
) -> None:
    """Write what the re-review proposes for one stipulation.

    A PROPOSAL. ``adequacy`` is untouched — only :func:`mark_stipulation_adequacy`
    writes it, and only on the analyst's action. `finalize_after_revision`
    reads ``adequacy`` alone, so a proposal the analyst never confirmed can
    never approve a study.
    """
    if proposed not in {a.value for a in StipulationAdequacy}:
        raise RevisionError(f"invalid proposed adequacy {proposed!r}")
    stipulation.proposed_adequacy = proposed
    stipulation.proposed_from_check_id = check_id
    stipulation.proposed_check_outcome = check_outcome
    stipulation.proposed_at = datetime.utcnow()
    record_event(
        event_type="review.adequacy_proposed",
        submission_id=submission_id,
        payload={
            "stipulation_seq": stipulation.seq,
            "revision_id": revision_id,
            "proposed_adequacy": proposed,
            "check_id": check_id,
            "check_outcome": check_outcome,
        },
        session=session,
    )
    session.flush()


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
    require_open_study(session, submission_id)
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
    _apply_stage_transitions(session, submission_id, outcome, now)
    session.flush()
    return det
