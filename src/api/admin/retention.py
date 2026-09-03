"""Admin-triggered retention sweep.

POST /api/admin/retention/sweep — run one pass synchronously. The window
comes from RetentionSettings (admin panel); the sweeper itself enforces
the 1095-day floor via the Pydantic model.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from auth.dependency import AuthUser, get_current_user, require_install_admin
from retention.sweeper import run_retention_sweep

router = APIRouter(
    prefix="/retention",
    dependencies=[Depends(require_install_admin())],
)


class SweepResult(BaseModel):
    documents_purged: int
    llm_calls_purged: int
    blob_delete_failures: int
    ran_at: datetime


@router.post("/sweep", response_model=SweepResult)
def sweep(
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> SweepResult:
    report = run_retention_sweep(user_id=current_user.id)
    return SweepResult(
        documents_purged=report.documents_purged,
        llm_calls_purged=report.llm_calls_purged,
        blob_delete_failures=report.blob_delete_failures,
        ran_at=report.ran_at,
    )
