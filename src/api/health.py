"""Liveness probe.

Unauthenticated by design — uptime checks and Docker healthchecks hit
this without a Bearer token. Reports DB connectivity so a wedged DB
shows up as an unhealthy container.
"""

from __future__ import annotations

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from db.session import SessionLocal

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/healthz", include_in_schema=False)
def healthz() -> JSONResponse:
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover — failure surfaced to probes
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "down", "error": str(exc)[:200]},
        )
    return JSONResponse({"status": "ok"})
