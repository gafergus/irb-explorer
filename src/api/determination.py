"""Stage 5 determination API — run / state / decision / stipulations / letter,
and the PI-response loop.

Mirrors the jurisdictional + review routers. The determination outcome and the
letter confirmation are the HITL gates (design.md §3.3 constraint 3; letters are
drafts until confirmed). All routes require a session.

After a letter is confirmed the analyst has two doors (SME round two, item 3,
2026-09-14): close the study (`POST /api/studies/{id}/close`, unchanged) or
record the PI's response — ``POST .../determination/revision/pi-response``
uploads the response documents into a new revision, and ``POST
.../revisions/{rev}/review`` has the model re-run the checks behind the open
stipulations (`review/revision_runner.py`). Both are member surfaces of IRB
Review. What the model writes is a *proposal* per stipulation; the analyst
confirms it through the same adequacy route as before.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, cast

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
)
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import run_progress as progress
from api.schemas import DocumentOut, FindingOut
from audit.log import record_event
from auth.dependency import AuthUser, get_current_user, require_module_member
from auth.roles import Module
from db.models import (
    AuditEvent,
    DeidStatus,
    Determination,
    DeterminationLetter,
    DeterminationOutcome,
    Document,
    DocumentKind,
    Finding,
    ParseStatus,
    ReviewCheck,
    Revision,
    RevisionKind,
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
    StudyClosedError,
    all_stipulations_adequate,
    finalize_after_revision,
    latest_revision,
    mark_stipulation_adequacy,
    record_decision,
    record_revision,
    require_open_study,
    run_determination,
)
from ingest.upload import attach_document
from letters.generator import LetterError, confirm_letter, generate_letter
from pipeline import parse_and_deidentify
from review.revision_runner import (
    PROGRESS_STAGE as REVISION_REVIEW_STAGE,
)
from review.revision_runner import (
    run_revision_review_and_release,
)
from settings.models import StyleSettings
from settings.store import SettingsGroup, get_group
from style.api import LintFlagOut, lint_field
from upload_limits import MAX_DOCUMENT_BYTES
from uploads import UploadRejectedError, read_capped, safe_filename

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
    #: Which Stage 4 check / finding this came from — carried across from the
    #: draft so a PI response can be re-reviewed against the right check.
    #: Null for a stipulation the analyst typed from nothing.
    source_check_id: str | None = None
    source_finding_id: str | None = None


class StipulationOut(BaseModel):
    id: str
    seq: int
    text: str
    citation_section_id: str | None = None
    adequacy: str | None = None
    source_check_id: str | None = None
    #: What the last re-review proposed. A proposal: `adequacy` above is the
    #: analyst's call and stays null until they make it.
    proposed_adequacy: str | None = None
    proposed_from_check_id: str | None = None
    proposed_check_outcome: str | None = None
    proposed_at: datetime | None = None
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


class RevisionCheckOut(BaseModel):
    """One re-run check on a PI response — the same shape the analyst saw at
    Stage 4, without the DUAL VOCABULARY split (required_docs rides here)."""

    check_id: str
    outcome: str
    evidence_excerpt: str | None = None
    reasoning: str | None = None
    confidence: str | None = None
    citation_section_id: str | None = None


class RevisionReviewOut(BaseModel):
    """State of the model's re-review of one revision."""

    #: A worker is on it right now (in-process; see run_progress).
    running: bool
    current_step: str | None = None
    #: Rows the re-review has produced — the position, from the database.
    checks: list[RevisionCheckOut]
    findings: list[FindingOut]
    #: When the run finished, from the `review.revision_reviewed` event's row
    #: timestamp -- null until it has.
    reviewed_at: datetime | None = None
    #: Whether a review could be queued now: at least one response document
    #: is readable and none is still being processed.
    documents_processing: bool
    documents_readable: int


class RevisionOut(BaseModel):
    id: str
    cycle: int
    kind: str
    pi_response: str
    created_at: datetime | None
    documents: list[DocumentOut]
    review: RevisionReviewOut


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
    #: True once the latest letter is confirmed — the gate for the two
    #: post-letter actions (close the study / record a PI response).
    letter_confirmed: bool
    study_id: str
    study_status: str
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


def _revision_out(
    session: Session, det: Determination, revision: Revision, *, lint_enabled: bool
) -> RevisionOut:
    docs = (
        session.query(Document)
        .filter_by(revision_id=revision.id)
        .filter(Document.removed_at.is_(None))
        .order_by(Document.created_at, Document.id)
        .all()
    )
    checks = (
        session.query(ReviewCheck)
        .filter_by(revision_id=revision.id)
        .order_by(ReviewCheck.created_at, ReviewCheck.id)
        .all()
    )
    findings = (
        session.query(Finding)
        .filter_by(revision_id=revision.id)
        .order_by(Finding.created_at, Finding.id)
        .all()
    )
    reviewed = (
        session.query(AuditEvent)
        .filter_by(submission_id=det.submission_id, event_type="review.revision_reviewed")
        .order_by(AuditEvent.timestamp.desc())
        .all()
    )
    reviewed_at = next(
        (
            e.timestamp
            for e in reviewed
            if (e.payload or {}).get("revision_id") == revision.id
        ),
        None,
    )
    is_latest = revision.cycle == det.revision_cycle
    run = progress.state(REVISION_REVIEW_STAGE, det.submission_id)
    processing = any(
        d.parse_status in (ParseStatus.PENDING.value, ParseStatus.PARSING.value)
        or d.deid_status in (DeidStatus.PENDING.value, DeidStatus.RUNNING.value)
        for d in docs
    )
    readable = sum(1 for d in docs if d.deid_status == DeidStatus.DONE.value)
    return RevisionOut(
        id=revision.id,
        cycle=revision.cycle,
        kind=revision.kind,
        pi_response=revision.pi_response,
        created_at=revision.created_at,
        documents=[DocumentOut.model_validate(d) for d in docs],
        review=RevisionReviewOut(
            running=run.running and is_latest,
            current_step=run.current_step if is_latest else None,
            checks=[
                RevisionCheckOut(
                    check_id=c.check_id,
                    outcome=c.outcome,
                    evidence_excerpt=c.evidence_excerpt,
                    reasoning=c.reasoning,
                    confidence=c.confidence,
                    citation_section_id=c.citation_section_id,
                )
                for c in checks
            ],
            findings=[_finding_out(f, lint_enabled=lint_enabled) for f in findings],
            reviewed_at=reviewed_at,
            documents_processing=processing,
            documents_readable=readable,
        ),
    )


def _finding_out(finding: Finding, *, lint_enabled: bool) -> FindingOut:
    out = FindingOut.model_validate(finding)
    out.lint_flags = lint_field(
        finding.modified_text or finding.finding_text, enabled=lint_enabled
    )
    return out


def build_state(session: Session, submission_id: str) -> DeterminationState:
    det = (
        session.query(Determination)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    submission = cast(Submission, session.get(Submission, submission_id))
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
                source_check_id=s.source_check_id,
                proposed_adequacy=s.proposed_adequacy,
                proposed_from_check_id=s.proposed_from_check_id,
                proposed_check_outcome=s.proposed_check_outcome,
                proposed_at=s.proposed_at,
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
        letter_confirmed=bool(letter is not None and letter.confirmed_at is not None),
        study_id=submission.study_id,
        study_status=submission.study.status,
        revision_cycle=(det.revision_cycle if det else 0),
        revisions=[
            _revision_out(session, det, r, lint_enabled=lint_enabled)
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
                source_check_id=item.source_check_id,
                source_finding_id=item.source_finding_id,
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
    # The response must be the list that was just written, and
    # `det.stipulations` is not: it was loaded above to delete the old rows,
    # `session.delete` does not take a row out of a collection it is already
    # in, `session.add` does not put a new one in, and the session's
    # `expire_on_commit=False` means the commit did not expire it either.
    # `build_state` reads that collection, so unexpired it returned the
    # PREVIOUS list -- functional test W4, three calls, three stale bodies.
    session.refresh(det)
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
    except (RevisionError, StudyClosedError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    session.commit()
    return build_state(session, submission_id)


_PROCESSING = {
    "parse": (ParseStatus.PENDING.value, ParseStatus.PARSING.value),
    "deid": (DeidStatus.PENDING.value, DeidStatus.RUNNING.value),
}


def _refuse_closed_study(session: Session, submission_id: str) -> None:
    """409 on a closed study, for the routes that queue work rather than
    call a workflow function that would refuse for them. Functional test W6:
    a closed study is done, and there is no reopen."""
    try:
        require_open_study(session, submission_id)
    except StudyClosedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _require_confirmed_letter(session: Session, det: Determination | None) -> None:
    letter = _latest_letter(session, det)
    if letter is None or letter.confirmed_at is None:
        raise HTTPException(
            status_code=409,
            detail="confirm and issue the determination letter before recording the PI's response",
        )


@router.post(
    "/{submission_id}/determination/revision/pi-response",
    response_model=DeterminationState,
    dependencies=[Depends(require_module_member(Module.IRB_REVIEW))],
)
async def record_pi_response(
    submission_id: str,
    background: BackgroundTasks,
    user: Annotated[AuthUser, Depends(get_current_user)],
    files: list[UploadFile] = File(...),
    summary: str = Form(""),
    kinds: list[str] = Form([]),
    session: Session = Depends(get_session),
) -> DeterminationState:
    """Record the PI's response as a new revision carrying their documents.

    The response is PI-authored and may name people, so every document goes
    through parse + de-identification like any other upload; nothing here
    reads it. A `kinds` list parallel to `files` says what each one is (a
    revised consent form is a `consent`); absent, each is `other`.

    Refused before a letter is confirmed: a PI cannot respond to a
    determination the Board has not issued.
    """
    _require_submission(session, submission_id)
    _refuse_closed_study(session, submission_id)
    det = session.query(Determination).filter_by(submission_id=submission_id).one_or_none()
    _require_confirmed_letter(session, det)
    if not files:
        raise HTTPException(status_code=400, detail="at least one response document is required")
    if kinds and len(kinds) != len(files):
        raise HTTPException(status_code=400, detail="kinds must match files one to one")
    try:
        kind_enums = [DocumentKind(k) for k in kinds] if kinds else [
            DocumentKind.OTHER
        ] * len(files)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid kind: {exc}") from exc
    payloads: list[tuple[str, DocumentKind, bytes]] = []
    for upload, kind in zip(files, kind_enums, strict=True):
        if upload.filename is None:
            raise HTTPException(status_code=400, detail="filename required")
        try:
            data = read_capped(upload.file, MAX_DOCUMENT_BYTES, label="document")
        except UploadRejectedError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        if not data:
            raise HTTPException(status_code=400, detail=f"empty upload: {upload.filename}")
        payloads.append((safe_filename(upload.filename), kind, data))

    text = summary.strip() or f"PI response: {len(payloads)} document(s) attached."
    try:
        det = record_revision(
            session,
            submission_id,
            pi_response=text,
            kind=RevisionKind.PI_RESPONSE.value,
            user_id=user.email,
        )
    except (RevisionError, StudyClosedError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    revision = cast(Revision, latest_revision(det))
    submission = cast(Submission, session.get(Submission, submission_id))
    doc_ids: list[str] = []
    for filename, kind, data in payloads:
        document = attach_document(
            session,
            submission,
            kind=kind,
            filename=filename,
            data=data,
            revision_id=revision.id,
        )
        doc_ids.append(document.id)
        record_event(
            event_type="study.document_attached",
            submission_id=submission_id,
            user_id=user.email,
            user_id_fk=user.id,
            payload={
                "study_id": submission.study_id,
                "submission_id": submission_id,
                "document_id": document.id,
                "kind": kind.value,
                "revision_id": revision.id,
            },
            session=session,
        )
    session.commit()
    for doc_id in doc_ids:
        background.add_task(parse_and_deidentify, doc_id)
    return build_state(session, submission_id)


@router.post(
    "/{submission_id}/revisions/{revision_id}/review",
    status_code=202,
    dependencies=[Depends(require_module_member(Module.IRB_REVIEW))],
)
def review_revision(
    submission_id: str,
    revision_id: str,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    """Queue the model's re-review of a PI response.

    Synchronous refusals mirror the runner's pre-flight so the client gets
    the conflict now rather than digging it out of a failed background task:
    the revision must be this submission's latest cycle on a contingent
    determination, its documents must be through parse + de-identification
    with at least one readable, and no re-review may already be running.
    """
    _require_submission(session, submission_id)
    _refuse_closed_study(session, submission_id)
    det = session.query(Determination).filter_by(submission_id=submission_id).one_or_none()
    revision = session.get(Revision, revision_id)
    if det is None or revision is None or revision.determination_id != det.id:
        raise HTTPException(status_code=404, detail="revision not found for this submission")
    if det.outcome != DeterminationOutcome.CONTINGENT.value:
        raise HTTPException(
            status_code=409, detail="only a contingent determination has a response to review"
        )
    if revision.cycle != det.revision_cycle:
        raise HTTPException(
            status_code=409,
            detail=f"revision cycle {revision.cycle} is closed; only the latest cycle can be reviewed",
        )
    docs = (
        session.query(Document)
        .filter_by(revision_id=revision_id)
        .filter(Document.removed_at.is_(None))
        .all()
    )
    if any(
        d.parse_status in _PROCESSING["parse"] or d.deid_status in _PROCESSING["deid"]
        for d in docs
    ):
        raise HTTPException(
            status_code=409,
            detail="the response documents are still being parsed and de-identified",
        )
    if not any(d.deid_status == DeidStatus.DONE.value for d in docs):
        raise HTTPException(
            status_code=409,
            detail="this revision has no readable response document",
        )
    # Claim BEFORE queueing, under one lock -- a second click gets a 409
    # rather than a duplicate set of LLM calls.
    try:
        progress.begin(REVISION_REVIEW_STAGE, submission_id)
    except progress.AlreadyRunning as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    background.add_task(run_revision_review_and_release, submission_id, revision_id)
    return {"status": "queued"}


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
    except (RevisionError, StudyClosedError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    session.commit()
    return build_state(session, submission_id)
