"""/api/admin/settings/* — admin-only read/write of each settings group.

We rely on AUTH_ENABLED=False + BOOTSTRAP_ADMIN_EMAIL to get an admin dev
user without standing up a real IdP. A non-admin scenario uses
dependency_overrides to slot in a USER-role AuthUser.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import AuditEvent
from db.session import SessionLocal
from settings.models import AuthSettings, StorageSettings
from settings.store import SettingsGroup, get_group, set_group


@pytest.fixture(autouse=True)
def _admin_dev_user(monkeypatch):
    """Default in this file: dev user is auto-admin via BOOTSTRAP_ADMIN_EMAIL."""
    monkeypatch.setenv("AUTH_ENABLED", "False")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")


@pytest.fixture
def app() -> FastAPI:
    a = FastAPI()
    a.include_router(admin_router)
    return a


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


# ---- auth: admin-only enforcement ------------------------------------------


def test_non_admin_gets_403(app: FastAPI):
    def _non_admin() -> AuthUser:
        return AuthUser(
            id="u-non-admin",
            subject_id="s-x",
            email="bystander@e.com",
            module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
        )

    app.dependency_overrides[get_current_user] = _non_admin
    client = TestClient(app)
    resp = client.get("/api/admin/settings/auth")
    assert resp.status_code == 403


# ---- auth settings ---------------------------------------------------------


def test_get_auth_settings_returns_defaults(client: TestClient):
    resp = client.get("/api/admin/settings/auth")
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "authentik_bundled"
    assert body["oidc_issuer"] is None
    assert body["oidc_client_secret"] is None


def test_put_auth_settings_round_trip(client: TestClient):
    resp = client.put(
        "/api/admin/settings/auth",
        json={
            "mode": "direct_oidc",
            "oidc_issuer": "https://idp.partner.edu",
            "oidc_client_id": "irb-app",
            "oidc_client_secret": "real-secret",
            "allowed_email_pattern": None,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    # Secret masked in response
    assert body["oidc_client_secret"] == "********"
    assert body["oidc_issuer"] == "https://idp.partner.edu"

    # The real value is in the DB (decrypted)
    cfg = get_group(SettingsGroup.AUTH)
    assert isinstance(cfg, AuthSettings)
    assert cfg.oidc_client_secret == "real-secret"


def test_put_auth_settings_masked_secret_keeps_existing_value(client: TestClient):
    # Seed with a real secret
    set_group(
        SettingsGroup.AUTH,
        AuthSettings(
            mode="direct_oidc",
            oidc_issuer="https://idp.partner.edu",
            oidc_client_secret="original-secret",
        ),
    )
    # Update everything except the secret — submit "********" for it
    resp = client.put(
        "/api/admin/settings/auth",
        json={
            "mode": "direct_oidc",
            "oidc_issuer": "https://idp.new-host.edu",
            "oidc_client_secret": "********",
        },
    )
    assert resp.status_code == 200
    cfg = get_group(SettingsGroup.AUTH)
    assert isinstance(cfg, AuthSettings)
    assert cfg.oidc_issuer == "https://idp.new-host.edu"
    assert cfg.oidc_client_secret == "original-secret"


# ---- storage settings ------------------------------------------------------


def test_put_storage_settings_with_real_secret_then_mask(client: TestClient):
    resp = client.put(
        "/api/admin/settings/storage",
        json={
            "backend": "s3",
            "s3_bucket": "irb-blobs",
            "s3_region": "us-east-1",
            "s3_access_key_id": "AKIA...",
            "s3_secret_access_key": "hunter2",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["s3_secret_access_key"] == "********"
    cfg = get_group(SettingsGroup.STORAGE)
    assert isinstance(cfg, StorageSettings)
    assert cfg.s3_secret_access_key == "hunter2"


# ---- LLM settings ----------------------------------------------------------


def test_put_llm_settings_changes_provider_and_model(client: TestClient):
    resp = client.put(
        "/api/admin/settings/llm",
        json={"provider": "openai_direct", "model": "gpt-5"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "openai_direct"
    assert body["model"] == "gpt-5"


def test_get_llm_settings_returns_defaults(client: TestClient):
    resp = client.get("/api/admin/settings/llm")
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "anthropic_direct"
    assert body["model"] == "claude-opus-4-6"


# ---- retention settings ----------------------------------------------------


def test_put_retention_settings_enforces_floor(client: TestClient):
    resp = client.put(
        "/api/admin/settings/retention",
        json={
            "originals_days": 365,  # below the 1095 floor
            "llm_blobs_days": 1095,
            "sweep_cron": "0 3 * * *",
        },
    )
    assert resp.status_code == 422
    assert "originals_days" in resp.text


def test_put_retention_settings_accepts_longer_window(client: TestClient):
    resp = client.put(
        "/api/admin/settings/retention",
        json={
            "originals_days": 1825,  # 5 years
            "llm_blobs_days": 1095,
            "sweep_cron": "0 4 * * *",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["originals_days"] == 1825


# ---- audit trail -----------------------------------------------------------


def test_writes_emit_settings_changed_audit_event(client: TestClient):
    client.put(
        "/api/admin/settings/llm",
        json={"provider": "openai_direct", "model": "gpt-5"},
    )
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "settings.changed")
        ).all()
    assert any(
        ev.payload and ev.payload.get("group") == "llm" for ev in events
    )


# --- the auth write path is not held together by `assert` --------------------


def test_the_auth_write_path_narrows_types_with_real_checks():
    """`assert` is stripped by `python -O`; a permission check must not be.

    `put_auth_settings` used to narrow `get_group`'s union with
    ``assert isinstance(existing, AuthSettings)`` and
    ``assert isinstance(merged, AuthSettings)``. Both guarded the object that
    `_authorize_identity_change` and `_authorize_group_map_change` then read
    their fields off, so under `-O` a wrong type would surface as an
    `AttributeError` from inside an authorization decision rather than as a
    refusal before it. They are gone: `_auth_group()` raises a real
    `RuntimeError`, and `_merge_secrets` is generic so it returns the type it
    was handed and needs no narrowing at all.

    Structural rather than behavioural because the behaviour it forbids only
    appears under an interpreter flag the suite does not run with — the same
    reason `test_record_event_is_the_only_writer_in_src` is structural.

    Mutation: restore either `assert isinstance(...)` line, or add an `assert`
    to any other function named below. This fails and names the function.
    """
    import ast
    import inspect
    import pathlib

    from api.admin import settings as module

    guarded = {
        "put_auth_settings",
        "_auth_group",
        "_merge_secrets",
        "_identity_fields_changed",
        "_authorize_identity_change",
        "_authorize_group_map_change",
        "_modules_touched_by",
        "_module_of",
    }
    source = pathlib.Path(inspect.getfile(module)).read_text(encoding="utf-8")
    tree = ast.parse(source)
    offenders = [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name in guarded
        and any(isinstance(inner, ast.Assert) for inner in ast.walk(node))
    ]
    assert offenders == [], (
        f"authorization path relies on `assert`, which -O removes: {offenders}"
    )
    # And the set is real — a typo in a name above would make this vacuous.
    found = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }
    assert guarded <= found, f"guarded names not in the module: {guarded - found}"
