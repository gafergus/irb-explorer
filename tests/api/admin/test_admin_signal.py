"""Tests for /api/admin/signal/* — consent gate and export endpoint.

Auth pattern mirrors test_settings_api.py: AUTH_ENABLED=False +
BOOTSTRAP_ADMIN_EMAIL gives an admin dev user without a real IdP.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import AuditEvent, UserRole
from db.session import SessionLocal
from settings.models import TelemetrySettings
from settings.store import SettingsGroup, get_group, set_group


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _admin_dev_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """Auth stub: dev user is auto-admin via BOOTSTRAP_ADMIN_EMAIL."""
    monkeypatch.setenv("AUTH_ENABLED", "False")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")


@pytest.fixture()
def app() -> FastAPI:
    a = FastAPI()
    a.include_router(admin_router)
    return a


@pytest.fixture()
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


# ---------------------------------------------------------------------------
# Auth enforcement
# ---------------------------------------------------------------------------


def test_non_admin_gets_403_on_consent(app: FastAPI) -> None:
    def _non_admin() -> AuthUser:
        return AuthUser(
            id="u-non-admin",
            subject_id="s-x",
            email="bystander@e.com",
            module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
        )

    app.dependency_overrides[get_current_user] = _non_admin
    c = TestClient(app)
    resp = c.post(
        "/api/admin/signal/consent",
        json={"consented_by": "Alice", "clause_version": "v1"},
    )
    assert resp.status_code == 403


def test_non_admin_gets_403_on_export(app: FastAPI) -> None:
    def _non_admin() -> AuthUser:
        return AuthUser(
            id="u-non-admin",
            subject_id="s-x",
            email="bystander@e.com",
            module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
        )

    app.dependency_overrides[get_current_user] = _non_admin
    c = TestClient(app)
    resp = c.get("/api/admin/signal/export")
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Consent gate: GET export before consent
# ---------------------------------------------------------------------------


def test_get_export_returns_409_before_consent(client: TestClient) -> None:
    resp = client.get("/api/admin/signal/export")
    assert resp.status_code == 409
    assert "data_rights_consent" in resp.json()["detail"]


def test_get_export_returns_409_with_consent_but_export_disabled(
    client: TestClient,
) -> None:
    """Consent alone is not enough — export_enabled must also be True."""
    # Record consent via POST
    client.post(
        "/api/admin/signal/consent",
        json={"consented_by": "Alice", "clause_version": "v1"},
    )
    # export_enabled is still False (default)
    resp = client.get("/api/admin/signal/export")
    assert resp.status_code == 409


def test_get_export_returns_409_with_export_enabled_but_no_consent(
    client: TestClient,
) -> None:
    """export_enabled alone is not enough — consent must also be True."""
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)
    set_group(SettingsGroup.TELEMETRY, cfg.model_copy(update={"export_enabled": True}))
    # data_rights_consent is still False
    resp = client.get("/api/admin/signal/export")
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# Consent POST
# ---------------------------------------------------------------------------


def test_post_consent_sets_consent_fields(client: TestClient) -> None:
    resp = client.post(
        "/api/admin/signal/consent",
        json={"consented_by": "Alice Smith", "clause_version": "v2025-01"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["data_rights_consent"] is True
    assert body["consent_recorded_by"] == "Alice Smith"
    assert body["consent_clause_version"] == "v2025-01"
    assert body["consent_recorded_at"] is not None

    # Persisted in settings store
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)
    assert cfg.data_rights_consent is True
    assert cfg.consent_recorded_by == "Alice Smith"
    assert cfg.consent_clause_version == "v2025-01"
    assert cfg.consent_recorded_at is not None


def test_post_consent_writes_audit_event(client: TestClient) -> None:
    client.post(
        "/api/admin/signal/consent",
        json={"consented_by": "Bob Jones", "clause_version": "v2025-06"},
    )
    with SessionLocal() as session:
        events = session.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "signal.consent_recorded"
            )
        ).all()
    assert len(events) == 1
    ev = events[0]
    assert ev.payload is not None
    assert ev.payload["clause_version"] == "v2025-06"
    assert ev.payload["recorded_by"] == "Bob Jones"


# ---------------------------------------------------------------------------
# Full happy-path: consent + enable export + GET export
# ---------------------------------------------------------------------------


def test_get_export_returns_200_after_consent_and_enable(client: TestClient) -> None:
    # Step 1: record consent via the dedicated consent endpoint (audit-logged)
    client.post(
        "/api/admin/signal/consent",
        json={"consented_by": "Carol", "clause_version": "v1"},
    )
    # Step 2: enable export via settings — only export_enabled is accepted here
    resp_put = client.put(
        "/api/admin/settings/telemetry",
        json={"export_enabled": True},
    )
    assert resp_put.status_code == 200
    # Step 3: GET export
    resp = client.get("/api/admin/signal/export")
    assert resp.status_code == 200
    body = resp.json()
    assert "instance_id" in body
    assert "corpus_version" in body
    assert "catalog_version" in body
    assert "period_start" in body
    assert "period_end" in body
    assert "suggestions" in body
    assert isinstance(body["suggestions"], list)


def test_export_bundle_structure_content_free(client: TestClient) -> None:
    """Exported JSON must not contain submission_id, user_id, or llm_call_id."""
    # Enable both flags
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)
    set_group(
        SettingsGroup.TELEMETRY,
        cfg.model_copy(update={"export_enabled": True, "data_rights_consent": True}),
    )
    resp = client.get("/api/admin/signal/export")
    assert resp.status_code == 200
    raw = resp.text
    assert "submission_id" not in raw
    assert "user_id" not in raw
    assert "llm_call_id" not in raw


# ---------------------------------------------------------------------------
# Regression: PUT /settings/telemetry must not accept consent or instance_id
# ---------------------------------------------------------------------------


def test_put_telemetry_with_consent_field_is_422(client: TestClient) -> None:
    """PUT /settings/telemetry rejects data_rights_consent in the body (extra="forbid").

    The stored consent flag must remain False — no bypass of the audit gate.
    """
    resp = client.put(
        "/api/admin/settings/telemetry",
        json={"export_enabled": False, "data_rights_consent": True},
    )
    assert resp.status_code == 422

    # Stored value must still be False — no write occurred
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)
    assert cfg.data_rights_consent is False


def test_put_telemetry_with_instance_id_is_422(client: TestClient) -> None:
    """PUT /settings/telemetry rejects instance_id in the body (extra="forbid").

    instance_id must remain under the control of get_instance_id() alone.
    """
    from telemetry.instance import get_instance_id

    # Seed a stable instance_id so we have a known value to assert against
    original_id = get_instance_id()

    resp = client.put(
        "/api/admin/settings/telemetry",
        json={"export_enabled": False, "instance_id": "attacker-chosen-id"},
    )
    assert resp.status_code == 422

    # instance_id must be unchanged
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)
    assert cfg.instance_id == original_id


def test_put_export_enabled_alone_does_not_unlock_export(client: TestClient) -> None:
    """export_enabled=True without consent must still return 409.

    Ensures the two-gate check is not accidentally bypassed by the PUT endpoint.
    """
    resp_put = client.put(
        "/api/admin/settings/telemetry",
        json={"export_enabled": True},
    )
    assert resp_put.status_code == 200

    # data_rights_consent is still False — export must be 409
    resp = client.get("/api/admin/signal/export")
    assert resp.status_code == 409
    assert "data_rights_consent" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# ConsentRequest validation: min_length=1 on both string fields
# ---------------------------------------------------------------------------


def test_post_consent_empty_consented_by_is_422(client: TestClient) -> None:
    """Empty string for consented_by must be rejected with 422."""
    resp = client.post(
        "/api/admin/signal/consent",
        json={"consented_by": "", "clause_version": "v1"},
    )
    assert resp.status_code == 422


def test_post_consent_empty_clause_version_is_422(client: TestClient) -> None:
    """Empty string for clause_version must be rejected with 422."""
    resp = client.post(
        "/api/admin/signal/consent",
        json={"consented_by": "Alice", "clause_version": ""},
    )
    assert resp.status_code == 422
