"""JSON API for studies — v0.3 top-level intake.

A Study owns one or more Submissions (initial / modification /
continuing_review / rni). Each Submission owns one or more Documents.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from api.schemas import (
    DocumentOut,
    StageOut,
    StudyCreate,
    StudyCreated,
    StudyDetail,
    StudyPatch,
    StudySummary,
    SubmissionOut,
)
from api.stages import derive_current_stage, get_stages, initialize_stages
from auth.dependency import get_current_user
from db.models import (
    AuditEvent,
    DocumentKind,
    StageApplicability,
    StageName,
    Study,
    StudyStatus,
    Submission,
    SubmissionKind,
    SubmissionStage,
)
from db.session import get_session
from ingest.upload import attach_document
from pipeline import parse_and_deidentify

router = APIRouter(
    prefix="/api/studies",
    tags=["studies"],
    dependencies=[Depends(get_current_user)],
)


@router.post("", response_model=StudyCreated, status_code=201)
def create_study(
    body: StudyCreate, session: Session = Depends(get_session)
) -> StudyCreated:
    study = Study(
        title=body.title,
        pi_name=body.pi_name,
        description=body.description,
        status=StudyStatus.DRAFT,
    )
    session.add(study)
    session.flush()

    initial = Submission(study_id=study.id, kind=SubmissionKind.INITIAL)
    session.add(initial)
    session.flush()

    initialize_stages(session, initial.id)

    session.add(
        AuditEvent(
            event_type="study.created",
            payload={"study_id": study.id, "initial_submission_id": initial.id},
        )
    )
    session.commit()
    session.refresh(study)

    return StudyCreated(
        id=study.id,
        title=study.title,
        pi_name=study.pi_name,
        description=study.description,
        status=study.status,
        created_at=study.created_at,
        updated_at=study.updated_at,
        initial_submission_id=initial.id,
    )


@router.get("", response_model=list[StudySummary])
def list_studies(
    session: Session = Depends(get_session),
) -> list[StudySummary]:
    studies = (
        session.query(Study).order_by(Study.created_at.desc()).all()
    )
    out: list[StudySummary] = []
    for s in studies:
        # current stage is derived from the latest open submission's stages
        latest_sub = max(s.submissions, key=lambda x: x.created_at, default=None)
        current_stage = None
        doc_count = 0
        if latest_sub is not None:
            stages = get_stages(session, latest_sub.id)
            current_stage = derive_current_stage(stages)
            doc_count = sum(len(sub.documents) for sub in s.submissions)
        out.append(
            StudySummary(
                id=s.id,
                title=s.title,
                pi_name=s.pi_name,
                status=s.status,
                document_count=doc_count,
                current_stage=current_stage,
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
        )
    return out


@router.get("/{study_id}", response_model=StudyDetail)
def get_study(
    study_id: str, session: Session = Depends(get_session)
) -> StudyDetail:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")

    subs_out: list[SubmissionOut] = []
    for sub in sorted(study.submissions, key=lambda x: x.created_at):
        stages = get_stages(session, sub.id)
        subs_out.append(
            SubmissionOut(
                id=sub.id,
                kind=sub.kind,
                status=sub.status,
                submitted_at=sub.submitted_at,
                triage_classification=sub.triage_classification,
                corpus_version=sub.corpus_version,
                created_at=sub.created_at,
                documents=[DocumentOut.model_validate(d) for d in sub.documents],
                stages=[StageOut.model_validate(s) for s in stages],
            )
        )

    return StudyDetail(
        id=study.id,
        title=study.title,
        pi_name=study.pi_name,
        description=study.description,
        status=study.status,
        created_at=study.created_at,
        updated_at=study.updated_at,
        submissions=subs_out,
    )


@router.patch("/{study_id}", response_model=StudyDetail)
def patch_study(
    study_id: str,
    body: StudyPatch,
    session: Session = Depends(get_session),
) -> StudyDetail:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(
            status_code=409, detail="study is not draft; edits are blocked"
        )

    changed: list[str] = []
    if body.title is not None:
        study.title = body.title
        changed.append("title")
    if body.pi_name is not None:
        study.pi_name = body.pi_name
        changed.append("pi_name")
    if body.description is not None:
        study.description = body.description
        changed.append("description")

    if changed:
        session.add(
            AuditEvent(
                event_type="study.details_updated",
                payload={"study_id": study.id, "fields_changed": changed},
            )
        )
    session.commit()
    session.refresh(study)
    return get_study(study.id, session)


@router.post(
    "/{study_id}/documents", response_model=DocumentOut, status_code=201
)
async def attach_document_to_study(
    study_id: str,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    kind: str = Form(...),
    session: Session = Depends(get_session),
) -> DocumentOut:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(
            status_code=409, detail="study is not draft; documents are locked"
        )
    if file.filename is None:
        raise HTTPException(status_code=400, detail="filename required")
    try:
        kind_enum = DocumentKind(kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid kind: {kind}") from exc

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty upload")

    # Pick the open submission — initial while drafting.
    submission = next(
        (sub for sub in study.submissions if sub.submitted_at is None), None
    )
    if submission is None:
        raise HTTPException(
            status_code=409, detail="no open submission to attach document to"
        )

    document = attach_document(
        session, submission, kind=kind_enum, filename=file.filename, data=data
    )
    session.add(
        AuditEvent(
            event_type="study.document_attached",
            payload={
                "study_id": study.id,
                "submission_id": submission.id,
                "document_id": document.id,
                "kind": kind,
            },
        )
    )
    session.commit()
    session.refresh(document)

    background.add_task(parse_and_deidentify, document.id)
    return DocumentOut.model_validate(document)


@router.post("/{study_id}/submit", response_model=StudyDetail)
def submit_for_review(
    study_id: str, session: Session = Depends(get_session)
) -> StudyDetail:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(status_code=409, detail="study already submitted")

    submission = next(
        (sub for sub in study.submissions if sub.submitted_at is None), None
    )
    if submission is None or len(submission.documents) == 0:
        raise HTTPException(
            status_code=422, detail="cannot submit: no documents attached"
        )

    now = datetime.utcnow()
    submission.submitted_at = now
    study.status = StudyStatus.ACTIVE

    intake = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission.id, stage_name=StageName.INTAKE)
        .one()
    )
    intake.applicability = StageApplicability.APPLICABLE
    intake.completed_at = now
    session.add(
        AuditEvent(
            submission_id=submission.id,
            event_type="stage.intake_completed",
            payload={
                "study_id": study.id,
                "submission_id": submission.id,
                "previous_applicability": "applicable",
                "completed_at": now.isoformat(),
            },
        )
    )

    juris = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission.id, stage_name=StageName.JURISDICTIONAL)
        .one()
    )
    juris.applicability = StageApplicability.APPLICABLE
    juris.entered_at = now
    session.add(
        AuditEvent(
            submission_id=submission.id,
            event_type="stage.juris_entered",
            payload={
                "study_id": study.id,
                "submission_id": submission.id,
                "applicability": "applicable",
                "entered_at": now.isoformat(),
            },
        )
    )

    session.add(
        AuditEvent(
            event_type="study.submitted_for_review",
            payload={"study_id": study.id, "submission_id": submission.id},
        )
    )
    session.commit()
    return get_study(study.id, session)
