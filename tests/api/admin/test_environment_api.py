"""/api/admin/environment/* — the in-app "typed .env" replacement.

Anthropic key / offline are desktop-only (404 outside AUTH_MODE=local, since
a server deploy's key comes from real process env / container secrets, not
this endpoint). Feature flags (brand_admin_enabled) are mode-agnostic.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole


def _admin_user() -> AuthUser:
    """The install's administrator.

    `/api/admin/environment` moved behind `require_system_admin` on
    2026-09-04 — feature flags, the Anthropic key and the offline switch are
    install-wide, and a module admin reaching them was one more instance of
    "admin of ANY module" standing in for install authority. Deliberately
    holds NO module role, so nothing here can pass by way of one.
    """
    return AuthUser(
        id="u-admin",
        subject_id="s-admin",
        email="admin@e.com",
        module_roles={},
        is_system_admin=True,
    )


@pytest.fixture
def app() -> FastAPI:
    a = FastAPI()
    a.include_router(admin_router)
    a.dependency_overrides[get_current_user] = _admin_user
    return a


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def test_get_environment_defaults(client: TestClient):
    body = client.get("/api/admin/environment").json()
    assert body["brand_admin_enabled"] is True
    assert body["local_mode"] is False


def test_put_flags_persists(client: TestClient):
    r = client.put("/api/admin/environment/flags", json={"brand_admin_enabled": False})
    assert r.status_code == 200
    assert r.json()["brand_admin_enabled"] is False
    assert client.get("/api/admin/environment").json()["brand_admin_enabled"] is False


def test_anthropic_key_endpoints_404_outside_local_mode(client: TestClient):
    r = client.put("/api/admin/environment/anthropic-key", json={"api_key": "sk-test"})
    assert r.status_code == 404
    r2 = client.post("/api/admin/environment/offline")
    assert r2.status_code == 404


def test_anthropic_key_and_offline_in_local_mode(monkeypatch, tmp_path, client: TestClient):
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("IRB_DATA_DIR", str(tmp_path))

    r = client.put("/api/admin/environment/anthropic-key", json={"api_key": "sk-test-123"})
    assert r.status_code == 200
    assert r.json()["has_anthropic_key"] is True

    status = client.get("/api/admin/environment").json()
    assert status["local_mode"] is True
    assert status["has_anthropic_key"] is True

    r2 = client.post("/api/admin/environment/offline")
    assert r2.status_code == 200
    assert r2.json()["offline"] is True


def test_anthropic_key_rejects_bad_prefix(monkeypatch, tmp_path, client: TestClient):
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("IRB_DATA_DIR", str(tmp_path))
    r = client.put("/api/admin/environment/anthropic-key", json={"api_key": "not-a-key"})
    assert r.status_code == 400


@pytest.mark.parametrize(
    "roles",
    [
        {Module.IRB_REVIEW: ModuleRole.ANALYST},
        {Module.IRB_REVIEW: ModuleRole.ADMIN},
        {Module.IRB_REVIEW: ModuleRole.ADMIN, Module.CONSENT: ModuleRole.ADMIN},
    ],
    ids=["analyst", "one-module-admin", "admin-of-every-module"],
)
def test_anyone_short_of_the_system_tier_gets_403(app: FastAPI, roles):
    """Not just an analyst. Admin of every module is refused too — the
    environment flags, the Anthropic key and the offline switch are the
    install's, not a module's.

    Mutation: gate this router on `require_any_module_admin`. The two admin
    cases answer 200.
    """

    def _caller() -> AuthUser:
        return AuthUser(
            id="u-non-admin",
            subject_id="s-x",
            email="bystander@e.com",
            module_roles=roles,
        )

    app.dependency_overrides[get_current_user] = _caller
    client = TestClient(app)
    assert client.get("/api/admin/environment").status_code == 403
