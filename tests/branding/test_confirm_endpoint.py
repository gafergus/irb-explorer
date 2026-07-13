from datetime import datetime

from fastapi.testclient import TestClient

from app import create_app
from db.models import BrandAsset, BrandKitVersion, InstitutionBrand
from db.session import SessionLocal


def _seed_version() -> int:
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            extracted_at=datetime.utcnow(),
            raw_kit={"primary_candidates": ["#a51c30"]},
            applied_kit={
                "primary": "#a51c30", "secondary": "#1e1e1e", "accent": "#7a5c0d",
                "surface": "#ffffff", "surface_alt": "#f7f7f7",
                "text": "#111827", "text_muted": "#6b7280",
                "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
                "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
                "radius_px": 6, "logo_asset_id": None, "favicon_asset_id": None,
                "light_dark_intent": "light",
            },
            contrast_report={"all_pass": True, "tokens": []},
        )
        s.add(v); s.commit(); return v.id


def test_confirm_flips_active_pointer(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    version_id = _seed_version()
    client = TestClient(create_app())
    r = client.post(
        f"/api/admin/brand/version/{version_id}/confirm",
        json={
            "applied_kit": {
                "primary": "#a51c30", "secondary": "#1e1e1e", "accent": "#7a5c0d",
                "surface": "#ffffff", "surface_alt": "#f7f7f7",
                "text": "#111827", "text_muted": "#6b7280",
                "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
                "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
                "radius_px": 6, "logo_asset_id": None, "favicon_asset_id": None,
                "light_dark_intent": "light",
            },
            "per_token_decisions": [],
        },
    )
    assert r.status_code == 200
    assert r.json()["active_version_id"] == version_id

    with SessionLocal() as s:
        brand = s.get(InstitutionBrand, 1)
        assert brand.active_version_id == version_id
        v = s.get(BrandKitVersion, version_id)
        assert v.confirmed_at is not None


def test_assets_endpoint_serves_bytes(tmp_path, monkeypatch):
    from config import get_settings
    blob_dir = get_settings().storage_dir / "brand"
    blob_dir.mkdir(parents=True, exist_ok=True)
    sha = "a" * 64
    (blob_dir / f"{sha}.png").write_bytes(b"\x89PNG")
    version_id = _seed_version()
    with SessionLocal() as s:
        s.add(BrandAsset(
            version_id=version_id, kind="logo", sha256=sha,
            mime_type="image/png", byte_size=4, metadata_json={},
        )); s.commit()

    client = TestClient(create_app())
    r = client.get(f"/api/brand/assets/{sha}")
    assert r.status_code == 200
    assert r.content.startswith(b"\x89PNG")
