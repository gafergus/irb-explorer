from datetime import datetime

from fastapi.testclient import TestClient

from app import create_app
from db.models import BrandKitVersion, InstitutionBrand
from db.session import SessionLocal


def test_active_brand_404_when_not_set_up():
    client = TestClient(create_app())
    response = client.get("/api/brand/active")
    assert response.status_code == 404


def test_active_brand_returns_kit_when_pointer_set():
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            extracted_at=datetime.utcnow(),
            raw_kit={"primary": "#000000"},
            applied_kit={
                "primary": "#a51c30", "secondary": "#1e1e1e", "accent": "#7a5c0d",
                "surface": "#ffffff", "surface_alt": "#f7f7f7",
                "text": "#111827", "text_muted": "#6b7280",
                "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
                "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
                "radius_px": 6,
                "logo_asset_id": None, "favicon_asset_id": None,
                "light_dark_intent": "light",
            },
            contrast_report={"all_pass": True},
            confirmed_at=datetime.utcnow(),
        )
        s.add(v)
        s.flush()
        s.add(InstitutionBrand(id=1, active_version_id=v.id))
        s.commit()

    client = TestClient(create_app())
    response = client.get("/api/brand/active")
    assert response.status_code == 200
    body = response.json()
    assert body["kit"]["primary"] == "#a51c30"
    assert "--primary:" in body["css_variables"]
    assert body["logo_url"] is None  # no asset attached in this fixture
