from datetime import datetime

from fastapi.testclient import TestClient

from app import create_app
from config import get_settings
from db.models import BrandAsset, BrandKitVersion, InstitutionBrand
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


def test_asset_serves_when_duplicate_sha256_rows_exist():
    # The same logo blob is content-addressed (stored once) but gets a fresh
    # brand_assets row on every extraction run. Re-extracting the same site
    # leaves multiple rows with one sha256 — the endpoint must still serve it.
    sha = "a" * 64
    body = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            extracted_at=datetime.utcnow(),
            raw_kit={}, applied_kit={}, contrast_report={"all_pass": True},
        )
        s.add(v)
        s.flush()
        for _ in range(2):  # two extraction runs of the same site
            s.add(BrandAsset(
                version_id=v.id, kind="logo", sha256=sha,
                mime_type="image/svg+xml", byte_size=len(body), metadata_json={},
            ))
        s.commit()
    blob_dir = get_settings().storage_dir / "brand"
    blob_dir.mkdir(parents=True, exist_ok=True)
    (blob_dir / f"{sha}.svg").write_bytes(body)

    client = TestClient(create_app())
    response = client.get(f"/api/brand/assets/{sha}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.content == body
