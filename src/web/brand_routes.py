"""HTTP routes for institution branding (read-only + admin)."""
from __future__ import annotations

import os

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, HttpUrl

from branding.css import render_css_variables
from branding.models import BrandKit
from branding.pipeline import extract_and_score
from db.models import BrandAsset, BrandKitVersion, InstitutionBrand
from db.session import SessionLocal

router = APIRouter()


def _resolve_asset_url(session, asset_id: int | None) -> str | None:
    """Convert a brand_assets.id to the public /api/brand/assets/{sha256} URL."""
    if asset_id is None:
        return None
    asset = session.get(BrandAsset, asset_id)
    if asset is None:
        return None
    return f"/api/brand/assets/{asset.sha256}"


def _require_admin_enabled():
    # OPEN-B1: real RBAC will replace this. Until auth lands, gate via env.
    if os.environ.get("BRAND_ADMIN_ENABLED", "").lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=404, detail="not found")


class ExtractRequest(BaseModel):
    url: HttpUrl
    guidelines_url: HttpUrl | None = None


@router.post("/api/admin/brand/extract")
def post_extract(req: ExtractRequest, bg: BackgroundTasks) -> dict:
    _require_admin_enabled()
    # Sync invocation for now — easier to wire the wizard's status polling.
    # Move to background after R8 when Arq lands (mirrors pipeline.py pattern).
    version_id = extract_and_score(str(req.url), guidelines_url=str(req.guidelines_url) if req.guidelines_url else None)
    return {"version_id": version_id}


@router.get("/api/admin/brand/extract/{version_id}")
def get_extract_status(version_id: int) -> dict:
    _require_admin_enabled()
    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        if v is None:
            raise HTTPException(status_code=404, detail="version not found")
        return {
            "version_id": v.id,
            "status": "ready" if v.confirmed_at is None else "confirmed",
            "raw_kit": v.raw_kit,
            "applied_kit": v.applied_kit,
            "contrast_report": v.contrast_report,
        }


@router.get("/api/brand/active")
def get_active_brand() -> dict:
    with SessionLocal() as s:
        brand = s.get(InstitutionBrand, 1)
        if brand is None or brand.active_version_id is None:
            raise HTTPException(status_code=404, detail="no active brand kit")
        version = brand.active_version
        kit = BrandKit.model_validate(version.applied_kit)
        logo_url = _resolve_asset_url(s, kit.logo_asset_id)
        favicon_url = _resolve_asset_url(s, kit.favicon_asset_id)
        return {
            "kit": kit.model_dump(mode="json"),
            "css_variables": render_css_variables(kit),
            "version_id": version.id,
            "source_url": version.source_url,
            "logo_url": logo_url,
            "favicon_url": favicon_url,
        }
