from datetime import datetime

from fastapi.testclient import TestClient

from app import create_app
from db.models import BrandKitVersion, InstitutionBrand
from db.session import SessionLocal


def _seed(applied_primary: str) -> int:
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            extracted_at=datetime.utcnow(),
            raw_kit={},
            applied_kit={"primary": applied_primary, "secondary": "#1e1e1e", "accent": "#7a5c0d",
                "surface": "#ffffff", "surface_alt": "#f7f7f7", "text": "#111827", "text_muted": "#6b7280",
                "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
                "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
                "radius_px": 6, "logo_asset_id": None, "favicon_asset_id": None, "light_dark_intent": "light"},
            contrast_report={"all_pass": True, "tokens": []},
            confirmed_at=datetime.utcnow(),
        )
        s.add(v); s.commit(); return v.id


def test_rollback_flips_pointer_to_prior_version(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    old = _seed("#a51c30")
    new = _seed("#0066b2")
    with SessionLocal() as s:
        s.merge(InstitutionBrand(id=1, active_version_id=new)); s.commit()

    client = TestClient(create_app())
    versions = client.get("/api/admin/brand/versions").json()
    assert len(versions) == 2

    r = client.post(f"/api/admin/brand/rollback/{old}")
    assert r.status_code == 200
    assert r.json()["active_version_id"] == old
    with SessionLocal() as s:
        assert s.get(InstitutionBrand, 1).active_version_id == old


def test_deactivate_reverts_to_default_no_active_brand(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    v = _seed("#a51c30")
    with SessionLocal() as s:
        s.merge(InstitutionBrand(id=1, active_version_id=v)); s.commit()

    client = TestClient(create_app())
    assert client.get("/api/brand/active").status_code == 200

    r = client.post("/api/admin/brand/deactivate")
    assert r.status_code == 200
    assert r.json()["active_version_id"] is None
    # Active brand now resolves to "none" → the app falls back to its default theme.
    assert client.get("/api/brand/active").status_code == 404
    with SessionLocal() as s:
        assert s.get(InstitutionBrand, 1).active_version_id is None


def test_deactivate_is_idempotent_when_already_default(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    client = TestClient(create_app())
    r = client.post("/api/admin/brand/deactivate")
    assert r.status_code == 200
    assert r.json()["active_version_id"] is None
