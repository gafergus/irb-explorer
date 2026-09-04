"""Stage 5 determination API — run / state / decision / stipulations / letter.

Mirrors the jurisdictional + review routers. The determination outcome and the
letter confirmation are the HITL gates (design.md §3.3 constraint 3; letters are
drafts until confirmed). All routes require a session.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from audit.log import record_event
from auth.dependency import AuthUser, get_current_user
from db.models import (
    Determination,
    DeterminationLetter,
    StageName,
    Stipulation,
    Submission,
    SubmissionStage,
)
from db.session import get_session
from determination.stipulation_drafting import draft_stipulations
from determination.workflow import (
    DeterminationAlreadyDecidedError,
    DeterminationError,
    ReviewNotCompleteError,
    RevisionError,
    all_stipulations_adequate,
    finalize_after_revision,
    mark_stipulation_adequacy,
    record_decision,
    record_revision,
    run_determination,
)
from letters.generator import LetterError, confirm_letter, generate_letter
from settings.models import StyleSettings
from settings.store import SettingsGroup, get_group
from style.api import LintFlagOut, lint_field

router = APIRouter(
    prefix="/api/submissions",
    tags=["determination"],
    dependencies=[Depends(get_current_user)],
)


# --- schemas ---------------------------------------------------------------


class StipulationIn(BaseModel):
    seq: int
    text: str
    citation_section_id: str | None = None


class StipulationOut(BaseModel):
    id: str
    seq: int
    text: str
    citation_section_id: str | None = None
    adequacy: str | None = None
    # House-voice lint over the stipulation the PI will read. Advisory.
    lint_flags: list[LintFlagOut] = Field(default_factory=list)


class DraftStipulationOut(BaseModel):
    """A proposed stipulation the analyst has not confirmed.

    Deliberately NOT a `StipulationOut`: it has no `id` because no row exists.
    Nothing here reaches a letter until the analyst POSTs it back through
    `/determination/stipulations`, which is the confirm step (CLAUDE.md:
    letters are drafts until confirmed).
    """

    seq: int
    text: str
    citation_section_id: str | None = None
    citation: str
    #: Which Stage 4 check produced this, so the analyst can see what they are
    #: editing rather than being handed prose with no provenance.
    source_check_id: str
    source_finding_id: str | None = None
    severity: str
    lint_flags: list[LintFlagOut] = Field(default_factory=list)


class RevisionOut(BaseModel):
    cycle: int
    pi_response: str
    created_at: datetime | None


class LetterOut(BaseModel):
    id: str
    template_id: str
    rendered_markdown: str
    confirmed_at: datetime | None
    created_at: datetime | None


class DeterminationState(BaseModel):
    submission_id: str
    suggested_outcome: str | None
    outcome: str | None
    rationale: str | None
    # Lint over the analyst-authored rationale, which becomes the letter's
    # {{ rationale }} slot. Computed on read; never stored, never blocking.
    rationale_lint_flags: list[LintFlagOut] = Field(default_factory=list)
    decided_at: datetime | None
    stage_applicability: str
    stage_completed_at: datetime | None
    stipulations: list[StipulationOut]
    #: Proposed stipulations derived from the kept Stage 4 findings (SME ask
    #: 1.1: "It also did not generate any draft stipulations"). Computed on
    #: read, never stored. Empty once the analyst has confirmed a set —
    #: confirmed stipulations are the record, and re-proposing over them would
    #: invite an analyst to overwrite their own edits.
    draft_stipulations: list[DraftStipulationOut]
    letter: LetterOut | None
    revision_cycle: int
    revisions: list[RevisionOut]
    all_stipulations_adequate: bool


class DecisionIn(BaseModel):
    outcome: Literal["approved", "contingent", "deferred", "disapproved"]
    rationale: str | None = None


class StipulationsIn(BaseModel):
    stipulations: list[StipulationIn]


class RevisionIn(BaseModel):
    pi_response: str


class AdequacyIn(BaseModel):
    adequacy: Literal["adequate", "inadequate"]


class FinalizeIn(BaseModel):
    outcome: Literal["approved", "deferred", "disapproved"]


# --- helpers ---------------------------------------------------------------


def _require_submission(session: Session, submission_id: str) -> Submission:
    sub = session.get(Submission, submission_id)
    if sub is None:
        raise HTTPException(status_code=404, detail="submission not found")
    return sub


def _latest_letter(session: Session, det: Determination | None) -> DeterminationLetter | None:
    if det is None:
        return None
    letters = sorted(det.letters, key=lambda x: x.created_at or datetime.min)
    return letters[-1] if letters else None


def build_state(session: Session, submission_id: str) -> DeterminationState:
    det = (
        session.query(Determination)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    stage = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission_id, stage_name=StageName.DETERMINATION.value)
        .one_or_none()
    )
    letter = _latest_letter(session, det)
    stips = (
        sorted(det.stipulations, key=lambda s: s.seq) if det is not None else []
    )
    # Advisory house-voice lint over the analyst-authored prose that reaches
    # the PI. Read-time only: an analyst editing a rationale sees flags update
    # on the next fetch, with no column to go stale.
    lint_enabled = cast(StyleSettings, get_group(SettingsGroup.STYLE)).lint_enabled
    return DeterminationState(
        submission_id=submission_id,
        suggested_outcome=det.suggested_outcome if det else None,
        outcome=det.outcome if det else None,
        rationale=det.rationale if det else None,
        rationale_lint_flags=lint_field(
            det.rationale if det else None, enabled=lint_enabled
        ),
        decided_at=det.decided_at if det else None,
        stage_applicability=(stage.applicability if stage else "pending"),
        stage_completed_at=(stage.completed_at if stage else None),
        stipulations=[
            StipulationOut(
                id=s.id,
                seq=s.seq,
                text=s.text,
                citation_section_id=s.citation_section_id,
                adequacy=s.adequacy,
                lint_flags=lint_field(s.text, enabled=lint_enabled),
            )
            for s in stips
        ],
        draft_stipulations=(
            []
            if stips
            else [
                DraftStipulationOut(
                    seq=d.seq,
                    text=d.text,
                    citation_section_id=d.citation_section_id,
                    citation=d.citation,
                    source_check_id=d.source_check_id,
                    source_finding_id=d.source_finding_id,
                    severity=d.severity,
                    lint_flags=lint_field(d.text, enabled=lint_enabled),
                )
                for d in draft_stipulations(session, submission_id)
            ]
        ),
        revision_cycle=(det.revision_cycle if det else 0),
        revisions=[
            RevisionOut(cycle=r.cycle, pi_response=r.pi_response, created_at=r.created_at)
            for r in sorted(det.revisions, key=lambda x: x.cycle)
        ]
        if det
        else [],
        all_stipulations_adequate=(all_stipulations_adequate(det) if det else False),
        letter=(
            LetterOut(
                id=letter.id,
                template_id=letter.template_id,
                rendered_markdown=letter.rendered_markdown,
                confirmed_at=letter.confirmed_at,
                created_at=letter.created_at,
            )
            if letter
            else None
        ),
    )


# --- routes ----------------------------------------------------------------


@router.post("/{submission_id}/determination/run", response_model=DeterminationState)
def run(
    submission_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> DeterminationState:
    _require_submission(session, submission_id)
    try:
        run_determination(session, submission_id, user_id=user.email)
    except ReviewNotCompleteError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    session.commit()
    return build_state(session, submission_id)


@router.get("/{submission_id}/determination", response_model=DeterminationState)
def get_state(
    submission_id: str, session: Session = Depends(get_session)
) -> DeterminationState:
    _require_submission(session, submission_id)
    return build_state(session, submission_id)


@router.post("/{submission_id}/determination/decision", response_model=DeterminationState)
def decide(
    submission_id: str,
    body: DecisionIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> DeterminationState:
    _require_submission(session, submission_id)
    try:
        record_decision(
            session,
            submission_id,
            outcome=body.outcome,
            rationale=body.rationale,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except DeterminationAlreadyDecidedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DeterminationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    session.commit()
    return build_state(session, submission_id)


@router.post("/{submission_id}/determination/stipulations", response_model=DeterminationState)
def set_stipulations(
    submission_id: str,
    body: StipulationsIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> DeterminationState:
    _require_submission(session, submission_id)
    det = (
        session.query(Determination)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    if det is None:
        raise HTTPException(status_code=404, detail="run the determination first")
    # Replace the stipulation set (analyst edits the whole list in the panel).
    for old in list(det.stipulations):
        session.delete(old)
    session.flush()
    for item in sorted(body.stipulations, key=lambda s: s.seq):
        session.add(
            Stipulation(
                determination_id=det.id,
                seq=item.seq,
                text=item.text,
                citation_section_id=item.citation_section_id,
            )
        )
    record_event(
        event_type="determination.stipulations_set",
        submission_id=submission_id,
        user_id=user.email,
        user_id_fk=user.id,
        payload={"count": len(body.stipulations)},
        session=session,
    )
    session.commit()
    return build_state(session, submission_id)


@router.post("/{submission_id}/determination/letter", response_model=DeterminationState)
def draft_letter(
    submission_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> DeterminationState:
    _require_submission(session, submission_id)
    det = (
        session.query(Determination)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    if det is None or det.outcome is None:
        raise HTTPException(status_code=409, detail="decide an outcome before drafting a letter")
    try:
        generate_letter(session, det)
    except LetterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record_event(
        event_type="determination.letter_drafted",
        submission_id=submission_id,
        user_id=user.email,
        user_id_fk=user.id,
        payload={"outcome": det.outcome},
        session=session,
    )
    session.commit()
    return build_state(session, submission_id)


@router.post("/{submission_id}/determination/letter/confirm", response_model=DeterminationState)
def confirm(
    submission_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> DeterminationState:
    _require_submission(session, submission_id)
    det = (
        session.query(Determination)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    letter = _latest_letter(session, det)
    if letter is None:
        raise HTTPException(status_code=404, detail="no draft letter to confirm")
    if letter.confirmed_at is not None:
        raise HTTPException(status_code=409, detail="letter already confirmed")
    try:
        confirm_letter(session, letter)
    except LetterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record_event(
        event_type="determination.letter_confirmed",
        submission_id=submission_id,
        user_id=user.email,
        user_id_fk=user.id,
        payload={"letter_id": letter.id, "blob_ref": letter.blob_ref},
        session=session,
    )
    session.commit()
    return build_state(session, submission_id)


# --- Contingent PI-revision loop -------------------------------------------


@router.post("/{submission_id}/determination/revision", response_model=DeterminationState)
def submit_revision(
    submission_id: str,
    body: RevisionIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> DeterminationState:
    _require_submission(session, submission_id)
    try:
        record_revision(session, submission_id, pi_response=body.pi_response, user_id=user.email)
    except RevisionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    session.commit()
    return build_state(session, submission_id)


@router.post(
    "/{submission_id}/determination/stipulations/{stipulation_id}/adequacy",
    response_model=DeterminationState,
)
def judge_stipulation(
    submission_id: str,
    stipulation_id: str,
    body: AdequacyIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> DeterminationState:
    _require_submission(session, submission_id)
    try:
        mark_stipulation_adequacy(
            session,
            submission_id,
            stipulation_id=stipulation_id,
            adequacy=body.adequacy,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except RevisionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    session.commit()
    return build_state(session, submission_id)


@router.post("/{submission_id}/determination/finalize", response_model=DeterminationState)
def finalize(
    submission_id: str,
    body: FinalizeIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> DeterminationState:
    _require_submission(session, submission_id)
    try:
        finalize_after_revision(
            session,
            submission_id,
            outcome=body.outcome,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except RevisionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    session.commit()
    return build_state(session, submission_id)
