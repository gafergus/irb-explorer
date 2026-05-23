"""JSON API for submissions — replaces the old HTML POST/GET routes.

Endpoints:
- ``POST /api/submissions``  multipart upload, returns 201 with submission summary.
- ``GET  /api/submissions``  list summaries (newest first).
- ``GET  /api/submissions/{id}``  full detail including documents + stages.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from api.schemas import DocumentOut, StageOut, SubmissionCreated, SubmissionDetail, SubmissionSummary
from api.stages import derive_current_stage, get_stages, initialize_stages
from db.models import DocumentKind, Submission
from db.session import get_session
from ingest.upload import attach_document, create_submission
from pipeline import parse_and_deidentify

router = APIRouter(prefix="/api", tags=["submissions"])


@router.post("/submissions", response_model=SubmissionCreated, status_code=201)
async def create_submission_route(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    kind: str = Form(default=DocumentKind.PROTOCOL.value),
    session: Session = Depends(get_session),
) -> SubmissionCreated:
    if file.filename is None:
        raise HTTPException(status_code=400, detail="filename required")

    try:
        kind_enum = DocumentKind(kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid kind: {kind}") from exc

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty upload")

    submission = create_submission(session)
    document = attach_document(
        session, submission, kind=kind_enum, filename=file.filename, data=data
    )
    initialize_stages(session, submission.id)
    session.commit()
    session.refresh(submission)

    background.add_task(parse_and_deidentify, document.id)

    stages = get_stages(session, submission.id)
    return SubmissionCreated(
        id=submission.id,
        status=submission.status,
        current_stage=derive_current_stage(stages),
        created_at=submission.created_at,
    )


@router.get("/submissions", response_model=list[SubmissionSummary])
def list_submissions(
    session: Session = Depends(get_session),
) -> list[SubmissionSummary]:
    submissions = (
        session.query(Submission).order_by(Submission.created_at.desc()).all()
    )
    out: list[SubmissionSummary] = []
    for s in submissions:
        stages = get_stages(session, s.id)
        out.append(
            SubmissionSummary(
                id=s.id,
                status=s.status,
                current_stage=derive_current_stage(stages),
                created_at=s.created_at,
                document_count=len(s.documents),
            )
        )
    return out


@router.get("/submissions/{submission_id}", response_model=SubmissionDetail)
def get_submission(
    submission_id: str,
    session: Session = Depends(get_session),
) -> SubmissionDetail:
    submission = session.get(Submission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="submission not found")

    stages = get_stages(session, submission.id)
    return SubmissionDetail(
        id=submission.id,
        status=submission.status,
        current_stage=derive_current_stage(stages),
        created_at=submission.created_at,
        documents=[DocumentOut.model_validate(d) for d in submission.documents],
        stages=[StageOut.model_validate(s) for s in stages],
        corpus_version=submission.corpus_version,
    )
