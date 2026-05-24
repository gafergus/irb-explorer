"""HTTP routes for institution branding (read-only + admin)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from branding.css import render_css_variables
from branding.models import BrandKit
from db.models import BrandAsset, InstitutionBrand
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
