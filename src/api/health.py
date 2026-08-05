"""Liveness probe.

Unauthenticated by design — uptime checks and Docker healthchecks hit
this without a Bearer token. Reports DB connectivity so a wedged DB
shows up as an unhealthy container.
"""

from __future__ import annotations

import yaml
from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from db.session import SessionLocal
from resources import resource_root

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


class AppInfo(BaseModel):
    """What the app shell shows in its top bar, on every screen.

    The corpus version is here because it is this product's thesis: every
    citation resolves against a PINNED copy of the regulation, not against a
    model's memory of it. An analyst should be able to see which copy without
    going looking, and an auditor should be able to read it off a screenshot.
    """

    model_config = ConfigDict(extra="forbid")

    corpus_version: str
    corpus_pinned_at: str | None = None


@router.get("/app-info", response_model=AppInfo)
def app_info() -> AppInfo:
    from corpus.loader import current_corpus_version

    pinned_at: str | None = None
    try:
        meta_path = resource_root() / "corpus" / "cfr_45_46" / "_meta.yaml"
        if meta_path.exists():
            meta = yaml.safe_load(meta_path.read_text()) or {}
            raw = meta.get("pin_date") or meta.get("refreshed_at")
            pinned_at = str(raw) if raw else None
    except Exception:  # pragma: no cover - a missing pin date is not fatal
        pinned_at = None

    return AppInfo(
        corpus_version=current_corpus_version(), corpus_pinned_at=pinned_at
    )
