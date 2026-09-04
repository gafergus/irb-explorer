"""Stage 3 triage API — run / state / decision endpoints (R4 Task 4).

Three endpoints under `/api/submissions/{submission_id}/triage`:

- ``POST .../run`` → 202 ``{"status": "queued"}``; queues
  `triage.runner.run_triage` as a BackgroundTask. Refuses synchronously
  with 409 when the triage stage is not applicable (jurisdictional
  incomplete, or short-circuited to not_applicable) or when triage is
  already analyst-confirmed (mirrors the runner's `_preflight` semantics
  so the client never has to dig the conflict out of a failed background
  task).
- ``GET ...`` → 200 `TriageState` (classification null pre-run).
- ``POST .../decision`` → 200 updated `TriageClassificationOut`.

Error mapping for the decision endpoint (domain errors raised by
`triage.decisions.decide_triage`):

- `TriageNotRunError` (no classification row yet) → **404** — the resource
  being decided does not exist until the runner has produced it.
- `TriageAlreadyConfirmedError` (confirmed triage is immutable) → **409**.
- `TriageDecisionError` (validation-type: unknown review_type, incoherent
  action/review_type, missing or non-catalog reason_code) → **422**.

The decisions module only flushes — this router owns the commit.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from api.schemas import (
    RequirementsGapsOut,
    ReviewType,
    TriageClassificationOut,
    TriageState,
)
from auth.dependency import AuthUser, get_current_user
from db.models import (
    Document,
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
    TriageAction,
    TriageClassification,
)
from db.session import get_session
from triage.decisions import (
    TriageAlreadyConfirmedError,
    TriageDecisionError,
    TriageNotRunError,
    decide_triage,
)
from triage.document_requirements import evaluate_requirements
from triage.runner import run_triage

router = APIRouter(
    prefix="/api",
    tags=["triage"],
    dependencies=[Depends(get_current_user)],
)


class TriageDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["accept", "modify"]
    review_type: ReviewType
    reason_code: str | None = None


def build_triage_state(session: Session, submission_id: str) -> TriageState:
    """Assemble the Stage 3 state view-model for one submission.

    `requirements` is computed for the analyst-decided review type when one
    exists, else the LLM-proposed type; attached kinds come from the
    submission's documents. Both are null until a classification exists.
    `confirmed` reflects `Submission.triage_confirmed_at`.
    """
    row = (
        session.query(TriageClassification)
        .filter_by(submission_id=submission_id)
        .one_or_none()
    )
    classification: TriageClassificationOut | None = None
    requirements: RequirementsGapsOut | None = None
    if row is not None:
        classification = TriageClassificationOut.model_validate(row)
        review_type = row.analyst_review_type or row.proposed_review_type
        attached_kinds = [
            kind
            for (kind,) in session.query(Document.kind)
            .filter_by(submission_id=submission_id)
            # Same rule as the required-docs check: removed means missing.
            .filter(Document.removed_at.is_(None))
            .all()
        ]
        gaps = evaluate_requirements(review_type, attached_kinds)
        requirements = RequirementsGapsOut.model_validate(gaps.model_dump())

    stage = (
        session.query(SubmissionStage)
        .filter_by(
            submission_id=submission_id,
            stage_name=StageName.TRIAGE.value,
        )
        .one_or_none()
    )
    submission = session.get(Submission, submission_id)

    return TriageState(
        submission_id=submission_id,
        classification=classification,
        requirements=requirements,
        stage_applicability=(
            stage.applicability
            if stage is not None
            else StageApplicability.PENDING.value
        ),
        stage_entered_at=stage.entered_at if stage else None,
        stage_completed_at=stage.completed_at if stage else None,
        confirmed=(
            submission is not None and submission.triage_confirmed_at is not None
        ),
    )


def _require_submission(session: Session, submission_id: str) -> Submission:
    submission = session.get(Submission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="submission not found")
    return submission


@router.post("/submissions/{submission_id}/triage/run", status_code=202)
def run_triage_classifier(
    submission_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    """Queue the Stage 3 triage classifier for this submission.

    Synchronous refusals (409) — see module docstring: the triage stage
    must be applicable, and triage must not be analyst-confirmed.
    """
    submission = _require_submission(session, submission_id)

    stage = (
        session.query(SubmissionStage)
        .filter_by(
            submission_id=submission_id,
            stage_name=StageName.TRIAGE.value,
        )
        .one_or_none()
    )
    if stage is None or stage.applicability != StageApplicability.APPLICABLE.value:
        raise HTTPException(
            status_code=409,
            detail=(
                "triage stage not applicable — the jurisdictional stage is "
                "incomplete or short-circuited"
            ),
        )

    # Cheap mirror of the runner's _preflight so the conflict surfaces as a
    # synchronous 409 instead of a background failure.
    if submission.triage_confirmed_at is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "triage already confirmed; confirmed triage is immutable — "
                "re-running is not allowed"
            ),
        )

    # RACE: two rapid POSTs can both pass the checks above and queue
    # concurrently — the unique constraint on submission_id keeps data
    # coherent, but the double run burns duplicate LLM spend and may
    # produce a spurious triage.run_failed event on the second writer.
    # Real fix: an in-progress marker (Redis / DB flag) at the R8 Arq move.
    background_tasks.add_task(run_triage, submission_id)
    return {"status": "queued"}


@router.get(
    "/submissions/{submission_id}/triage",
    response_model=TriageState,
)
def get_triage_state(
    submission_id: str,
    session: Session = Depends(get_session),
) -> TriageState:
    """Current Stage 3 state — 200 with null classification when not yet run."""
    _require_submission(session, submission_id)
    return build_triage_state(session, submission_id)


@router.post(
    "/submissions/{submission_id}/triage/decision",
    response_model=TriageClassificationOut,
)
def decide_triage_classification(
    submission_id: str,
    body: TriageDecisionIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> TriageClassificationOut:
    """Record the analyst's HITL decision on the triage classification.

    `user_id` on the audit events is the analyst's email (human-readable
    actor string); `user_id_fk` is the `users.id` stored, with the analyst's
    name, on the
    classification row. The decisions module only flushes — this endpoint
    commits.
    """
    _require_submission(session, submission_id)
    try:
        row = decide_triage(
            session,
            submission_id=submission_id,
            action=TriageAction(body.action),
            review_type=body.review_type,
            reason_code=body.reason_code,
            user_id=user.email,
            user_id_fk=user.id,
        )
    except TriageAlreadyConfirmedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TriageNotRunError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TriageDecisionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    session.commit()
    return TriageClassificationOut.model_validate(row)
