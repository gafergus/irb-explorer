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


# --- who may reach which of this file's two routers --------------------------
#
# `web/brand_routes.py` is the one genuinely mixed router in the codebase: the
# wizard is install-admin, and two read routes are public because the theme
# renders on every page load, before sign-in. The structural check in
# tests/auth/test_router_scoping.py can only see that *a* router declares *a*
# dependency; these are the tests that say which router got which rule.


def _signed_in_as(app, **module_roles):
    """Replace the auth dependency with a user holding exactly these roles."""
    from auth.dependency import AuthUser, get_current_user

    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="u-analyst",
        subject_id="local:analyst",
        email="analyst@example.edu",
        module_roles=module_roles,
    )
    return TestClient(app)


def _an_analyst(app):
    from auth.roles import Module, ModuleRole

    return _signed_in_as(app, **{Module.IRB_REVIEW: ModuleRole.ANALYST})


def test_an_analyst_cannot_reach_the_brand_wizard(monkeypatch):
    """Being in a module is not being an admin of the install."""
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    client = _an_analyst(create_app())
    assert client.get("/api/admin/brand/versions").status_code == 403
    assert client.post("/api/admin/brand/deactivate").status_code == 403


def test_the_flag_is_checked_before_the_role(monkeypatch):
    """Disabled wizard is 404 for everyone, admin included.

    A non-admin must not be able to use a 403 to confirm the route exists
    while the flag is off. Router dependencies run in declaration order, which
    is what preserves this — see web/brand_routes.admin_router.
    """
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "false")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    assert TestClient(create_app()).get(
        "/api/admin/brand/versions"
    ).status_code == 404

    client = _an_analyst(create_app())
    assert client.get("/api/admin/brand/versions").status_code == 404


def test_the_theme_renders_for_someone_who_is_not_an_admin(monkeypatch):
    """The two public routes are why this file needed splitting at all.

    If the install-admin gate had been put on the whole router, the app would
    have lost its branding for every non-admin — silently, since the frontend
    falls back to the default theme on a 404.
    """
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    sha = "b" * 64
    body = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            extracted_at=datetime.utcnow(),
            raw_kit={},
            applied_kit={
                "primary": "#a51c30", "secondary": "#1e1e1e", "accent": "#7a5c0d",
                "surface": "#ffffff", "surface_alt": "#f7f7f7",
                "text": "#111827", "text_muted": "#6b7280",
                "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
                "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
                "radius_px": 6, "logo_asset_id": None, "favicon_asset_id": None,
                "light_dark_intent": "light",
            },
            contrast_report={"all_pass": True},
            confirmed_at=datetime.utcnow(),
        )
        s.add(v)
        s.flush()
        s.add(BrandAsset(
            version_id=v.id, kind="logo", sha256=sha,
            mime_type="image/svg+xml", byte_size=len(body), metadata_json={},
        ))
        s.add(InstitutionBrand(id=1, active_version_id=v.id))
        s.commit()
    blob_dir = get_settings().storage_dir / "brand"
    blob_dir.mkdir(parents=True, exist_ok=True)
    (blob_dir / f"{sha}.svg").write_bytes(body)

    client = _an_analyst(create_app())
    assert client.get("/api/brand/active").status_code == 200
    assert client.get(f"/api/brand/assets/{sha}").status_code == 200


def test_someone_with_no_module_at_all_still_gets_the_theme(monkeypatch):
    """No roles anywhere — a newly provisioned account. Still sees branding."""
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    client = _signed_in_as(create_app())
    assert client.get("/api/brand/active").status_code == 404  # none set up
    assert client.get("/api/admin/brand/versions").status_code == 403
