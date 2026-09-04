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


def _a_system_admin(app):
    """The install's administrator, holding NO module role at all.

    Empty `module_roles` deliberately: everything this caller reaches below,
    they reach through the tier, so an implementation that quietly still
    wanted a module role would fail rather than pass by accident.
    """
    from auth.dependency import AuthUser, get_current_user

    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="u-system",
        subject_id="local:system",
        email="system@example.edu",
        module_roles={},
        is_system_admin=True,
    )
    return TestClient(app)


def test_an_analyst_cannot_reach_the_brand_wizard(monkeypatch):
    """Being in a module is not being an admin of the install."""
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    client = _an_analyst(create_app())
    assert client.get("/api/admin/brand/versions").status_code == 403
    assert client.post("/api/admin/brand/deactivate").status_code == 403


def test_a_module_admin_cannot_reach_the_brand_wizard(monkeypatch):
    """The tenth call site that was wrong under "admin of ANY module".

    Re-skinning the institution and confirming a brand kit are install-wide
    acts — the theme renders on every page of every module, for everyone,
    signed in or not — and until 2026-09-04 a Consent-only admin could do
    both. This file only ever exercised an analyst and a caller with no roles
    at all, so the gate moved to `require_system_admin` with nothing asserting
    that the caller it was moved AWAY from is now refused.

    Admin of BOTH modules, not just one: that is the strongest thing anyone
    can be without the tier, and the property the tier exists for.

    Mutation: change `admin_router`'s gate in `web/brand_routes.py` back to
    `require_any_module_admin`. One edit is enough here, unlike the routers
    under `api/admin/__init__.py` — this router is mounted straight onto the
    app, so its own dependency is the only thing holding it. Both assertions
    then answer 200.
    """
    from auth.roles import Module, ModuleRole

    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    client = _signed_in_as(
        create_app(),
        **{
            Module.IRB_REVIEW: ModuleRole.ADMIN,
            Module.CONSENT: ModuleRole.ADMIN,
        },
    )
    assert client.get("/api/admin/brand/versions").status_code == 403
    assert client.post("/api/admin/brand/deactivate").status_code == 403


def test_a_system_admin_reaches_the_brand_wizard(monkeypatch):
    """The other direction, and the one without which "refuse everybody"
    would pass every test above — leaving an install whose branding nobody
    can ever set up.

    `deactivate` as well as the read: the wizard's writes are the part worth
    protecting, and a gate that admitted the listing while refusing the write
    would pass a read-only check.

    Mutation: make `require_system_admin` refuse unconditionally, or require
    a module role alongside the tier. Both assertions fail.
    """
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    client = _a_system_admin(create_app())
    assert client.get("/api/admin/brand/versions").status_code == 200
    assert client.post("/api/admin/brand/deactivate").status_code == 200


def test_the_flag_is_checked_before_the_role(monkeypatch):
    """Disabled wizard is 404 for everyone, admin included.

    A non-admin must not be able to use a 403 to confirm the route exists
    while the flag is off. Router dependencies run in declaration order, which
    is what preserves this — see web/brand_routes.admin_router.

    Asserted for a system admin too, since the tier landed: the flag decides
    whether the wizard EXISTS, and the strongest role in the install must not
    be able to reach a feature this deployment switched off.
    """
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "false")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    assert TestClient(create_app()).get(
        "/api/admin/brand/versions"
    ).status_code == 404

    client = _an_analyst(create_app())
    assert client.get("/api/admin/brand/versions").status_code == 404

    assert _a_system_admin(create_app()).get(
        "/api/admin/brand/versions"
    ).status_code == 404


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
