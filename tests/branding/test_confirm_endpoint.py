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


# --- the contrast override (SME ask 8.2 Q4, 2026-08-15) ----------------------
#
# Hard constraint #7 read "refuses any failing token", full stop. Asked
# whether that was the right policy or whether an institution whose brand
# colour happens to fail needs a way through, the SME answered "Override."
#
# So the constraint narrows rather than disappears: refusal is still the
# default, and getting past it takes a deliberate flag, a written reason, and
# an audit event naming every failing token and its measured ratio.

# A kit whose primary fails AA against the surface: pale yellow on white.
_FAILING_KIT = {
    "primary": "#f5e663", "secondary": "#1e1e1e", "accent": "#7a5c0d",
    "surface": "#ffffff", "surface_alt": "#f7f7f7",
    "text": "#111827", "text_muted": "#6b7280",
    "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
    "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
    "radius_px": 6, "logo_asset_id": None, "favicon_asset_id": None,
    "light_dark_intent": "light",
}


def _client(monkeypatch) -> TestClient:
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    return TestClient(create_app())


def test_a_failing_kit_is_still_refused_by_default(monkeypatch):
    """The override is opt-in. It cannot be reached by retrying."""
    version_id = _seed_version()
    r = _client(monkeypatch).post(
        f"/api/admin/brand/version/{version_id}/confirm",
        json={"applied_kit": _FAILING_KIT, "per_token_decisions": []},
    )
    assert r.status_code == 422
    assert "AA failures" in r.json()["detail"]


def test_an_override_without_a_reason_is_refused(monkeypatch):
    """An override with no reason is indistinguishable from a mis-click six
    months later."""
    version_id = _seed_version()
    r = _client(monkeypatch).post(
        f"/api/admin/brand/version/{version_id}/confirm",
        json={
            "applied_kit": _FAILING_KIT,
            "per_token_decisions": [],
            "override_contrast_failures": True,
        },
    )
    assert r.status_code == 422
    assert "override_reason is required" in r.json()["detail"]


def test_a_deliberate_acknowledged_override_is_accepted(monkeypatch):
    version_id = _seed_version()
    r = _client(monkeypatch).post(
        f"/api/admin/brand/version/{version_id}/confirm",
        json={
            "applied_kit": _FAILING_KIT,
            "per_token_decisions": [],
            "override_contrast_failures": True,
            "override_reason": "Institutional brand colour is fixed by policy.",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["active_version_id"] == version_id
    assert body["contrast_overridden"] is True
    assert body["failing_tokens"]


def test_the_override_is_audited_with_the_measured_ratios(monkeypatch):
    """An auditor asking "did anyone ship a kit that fails accessibility?"
    answers it by filtering one event type — and gets "yes, and by how much"."""
    from sqlalchemy import select

    from db.models import AuditEvent

    version_id = _seed_version()
    _client(monkeypatch).post(
        f"/api/admin/brand/version/{version_id}/confirm",
        json={
            "applied_kit": _FAILING_KIT,
            "per_token_decisions": [],
            "override_contrast_failures": True,
            "override_reason": "Institutional brand colour is fixed by policy.",
        },
    )
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "brand.contrast_override"
            )
        ).all()
        assert len(events) == 1
        payload = events[0].payload
        assert payload["failing_tokens"]
        assert payload["ratios"]
        assert all(isinstance(v, (int, float)) for v in payload["ratios"].values())
        assert "fixed by policy" in payload["reason"]


def test_a_passing_kit_records_no_override_event(monkeypatch):
    from sqlalchemy import select

    from db.models import AuditEvent

    version_id = _seed_version()
    passing = dict(_FAILING_KIT, primary="#a51c30")
    r = _client(monkeypatch).post(
        f"/api/admin/brand/version/{version_id}/confirm",
        json={"applied_kit": passing, "per_token_decisions": []},
    )
    assert r.status_code == 200
    assert r.json()["contrast_overridden"] is False
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "brand.contrast_override"
            )
        ).all()
        assert events == []
