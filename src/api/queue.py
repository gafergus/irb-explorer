"""An analyst's own queue, and who is working a submission.

SME round two, item 4 (2026-09-14), decision D3. Four routes on one router
gated by `require_module_member(Module.IRB_REVIEW)` — a member surface, not
an admin one, because an analyst claims their own work here and reads their
own list. The admin's view of everyone's work is `api/admin/queue.py`, on
`irb_router`, and the two share `review/queue.py` so they cannot disagree
about a row.

**Who may set the assignee is decided in the route, on top of the gate.**
The gate says "in IRB Review"; the route says which of two doors:

- an admin of the module (or the system tier, by the waterfall) may assign
  anyone, reassign, or clear — `source: "admin"`;
- an analyst may set it to THEMSELF, and only when nobody holds it —
  `source: "self_claim"`. Taking a submission off a colleague is a
  reassignment, and that is an administrator's act.

Everything else — who is assignable, a closed study — is `review/assignment.
py`'s refusal, surfaced as 409 with its own sentence.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from auth.dependency import AuthUser, get_current_user, require_module_member
from auth.roles import Module
from db.models import Submission
from db.session import get_session
from review.assignment import AssignmentRefused, assign_submission, unassign_submission
from review.queue import QueueRow, queue_rows

router = APIRouter(
    prefix="/api",
    tags=["queue"],
    dependencies=[Depends(require_module_member(Module.IRB_REVIEW))],
)


class QueueRowOut(BaseModel):
    """One open submission. Field by field, see `review/queue.py::QueueRow`."""

    submission_id: str
    submission_kind: str
    study_id: str
    study_title: str
    protocol_number: str | None
    pi_name: str
    study_status: str
    assignee_id: str | None
    assignee_name: str | None
    assigned_at: datetime | None
    current_stage: str | None
    stage_since: datetime
    settled: bool
    created_at: datetime
    live_run: bool

    model_config = ConfigDict(from_attributes=True)


def rows_out(rows: list[QueueRow]) -> list[QueueRowOut]:
    return [QueueRowOut.model_validate(r) for r in rows]


class AssigneeIn(BaseModel):
    user_id: str


class AssigneeOut(BaseModel):
    submission_id: str
    assignee_id: str | None
    assignee_name: str | None
    assigned_at: datetime | None


@router.get("/queue/mine", response_model=list[QueueRowOut])
def my_queue(
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> list[QueueRowOut]:
    """The caller's own rows, oldest first."""
    return rows_out(queue_rows(session, assignee_id=user.id))


@router.get("/queue/unassigned", response_model=list[QueueRowOut])
def unassigned_queue(session: Session = Depends(get_session)) -> list[QueueRowOut]:
    """The pool nobody holds — what an analyst may claim from, oldest first.

    A member surface rather than an admin one on purpose: self-claim
    (decision D3) is only possible if an analyst can see what is unclaimed.
    """
    return rows_out(queue_rows(session, unassigned_only=True))


def _assignee_out(submission: Submission) -> AssigneeOut:
    return AssigneeOut(
        submission_id=submission.id,
        assignee_id=submission.analyst_user_id_fk,
        assignee_name=submission.analyst_user_name,
        assigned_at=submission.assigned_at,
    )


@router.put("/submissions/{submission_id}/assignee", response_model=AssigneeOut)
def put_assignee(
    submission_id: str,
    body: AssigneeIn,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> AssigneeOut:
    """Assign (admin) or claim (analyst, self, unassigned only)."""
    current = session.get(Submission, submission_id)
    if current is None:
        raise HTTPException(status_code=404, detail="submission not found")

    if user.is_module_admin(Module.IRB_REVIEW):
        source = "admin"
    elif body.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="an analyst may only claim a submission for themself",
        )
    elif current.analyst_user_id_fk not in (None, user.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"already assigned to {current.analyst_user_name or 'someone else'}; "
                "ask an administrator to reassign it"
            ),
        )
    else:
        source = "self_claim"

    try:
        submission = assign_submission(
            session, submission_id, to_user_id=body.user_id, actor=user.id, source=source
        )
    except AssignmentRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    session.commit()
    return _assignee_out(submission)


@router.delete("/submissions/{submission_id}/assignee", response_model=AssigneeOut)
def delete_assignee(
    submission_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> AssigneeOut:
    """Clear the assignee. Administrators only: putting work back into the
    unassigned pool is a staffing decision, not an analyst's."""
    if not user.is_module_admin(Module.IRB_REVIEW):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin of irb_review required",
        )
    try:
        submission = unassign_submission(session, submission_id, actor=user.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="submission not found") from exc
    session.commit()
    return _assignee_out(submission)
