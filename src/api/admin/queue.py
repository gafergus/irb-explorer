"""The office's queue: every open submission, for the module's administrator.

SME round two, item 4 (2026-09-14): "the audit page is useless right now."
The trail says what happened; this says what is waiting and on whom. One row
per open submission — study, protocol number, PI, assignee, current stage,
how long it has been there, and whether a run is live on it — oldest first.

On `irb_router` (admin of IRB Review, or the system tier) because it names
every analyst's workload, which is a staffing view. An analyst's own rows are
`api/queue.py::my_queue`, a member surface. Both are built by
`review/queue.py::queue_rows`, so the two lists are the same rows filtered,
never two computations that can drift.

Assignment itself is NOT here: `PUT /api/submissions/{id}/assignee` lives on
the member router, because an analyst claiming an unassigned submission goes
through the same route as an administrator assigning one, and the route
decides which door was used.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.queue import QueueRowOut, rows_out
from auth.dependency import require_module_admin
from auth.roles import Module
from db.session import get_session
from review.queue import queue_rows

router = APIRouter(
    prefix="/queue",
    dependencies=[Depends(require_module_admin(Module.IRB_REVIEW))],
)


@router.get("", response_model=list[QueueRowOut])
def admin_queue(session: Session = Depends(get_session)) -> list[QueueRowOut]:
    """Every open submission, oldest first."""
    return rows_out(queue_rows(session))
