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
from db.models import UserRole


def _admin_user() -> AuthUser:
    return AuthUser(
        id="u-admin",
        subject_id="s-admin",
        email="admin@e.com",
        module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN},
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
    assert client.get("/api/admin/environment").status_code == 403
