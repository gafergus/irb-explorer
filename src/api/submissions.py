"""Read-only access to Submissions for Stage 2-6 panels."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.jurisdictional import build_jurisdictional_state
from api.review import build_review_state
from api.schemas import DocumentOut, StageOut, SubmissionDetail
from api.stages import derive_current_stage, get_stages
from api.triage import build_triage_state
from auth.dependency import get_current_user
from db.models import Submission
from db.session import get_session

router = APIRouter(
    prefix="/api",
    tags=["submissions"],
    dependencies=[Depends(get_current_user)],
)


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
        documents=[
            DocumentOut.model_validate(d)
            for d in submission.documents
            if d.removed_at is None
        ],
        stages=[StageOut.model_validate(s) for s in stages],
        corpus_version=submission.corpus_version,
        jurisdictional=build_jurisdictional_state(session, submission.id),
        triage=build_triage_state(session, submission.id),
        review=build_review_state(session, submission.id),
    )
