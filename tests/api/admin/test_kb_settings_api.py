"""/api/admin/settings/kb — the control that decides whether the knowledge
base is ever consulted.

This group shipped with no endpoint, which made the whole subsystem
unreachable: ``KBSettings.enabled``, ``retrieval_enabled`` and
``stages_enabled`` all default off/empty, so an admin could upload an SOP,
watch it parse, chunk and index, and ``kb.retrieve`` would still return ``[]``
forever. Same failure shape as the feedback group before it got an endpoint —
a correct default with nothing able to change it is not a default, it is a
permanent setting.

Auth pattern mirrors test_settings_api.py.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import UserRole
from kb.retrieve import retrieval_enabled_for


@pytest.fixture(autouse=True)
def _admin_dev_user(monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_non_admin_gets_403(app: FastAPI):
    def _non_admin() -> AuthUser:
        return AuthUser(
            id="u-non-admin",
            subject_id="s-x",
            email="bystander@e.com",
            module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
        )

    app.dependency_overrides[get_current_user] = _non_admin
    resp = TestClient(app).get("/api/admin/settings/kb")
    assert resp.status_code == 403


def test_get_returns_the_off_by_default_shape(client: TestClient):
    body = client.get("/api/admin/settings/kb").json()
    assert body["enabled"] is False
    assert body["retrieval_enabled"] is False
    assert body["stages_enabled"] == []
    assert body["top_k"] == 4


def test_put_round_trip_opens_retrieval_for_a_stage(client: TestClient):
    assert retrieval_enabled_for("review") is False

    resp = client.put(
        "/api/admin/settings/kb",
        json={
            "enabled": True,
            "retrieval_enabled": True,
            "stages_enabled": ["review", "determination"],
            "top_k": 4,
            "min_score": 0.35,
            "max_context_chars": 6000,
            "embedding_backend": "local_pack",
            "embedding_model": "bge-small-en-v1.5",
            "max_chunk_chars": 2000,
            "min_chunk_chars": 200,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["stages_enabled"] == ["review", "determination"]

    # The point of the endpoint: the gate the runner consults actually moved.
    assert retrieval_enabled_for("review") is True
    assert retrieval_enabled_for("triage") is False


def test_put_rejects_a_stage_that_is_not_retrievable(client: TestClient):
    """A typo must 422, not silently store a stage nothing will ever match."""
    resp = client.put(
        "/api/admin/settings/kb",
        json={
            "enabled": True,
            "retrieval_enabled": True,
            "stages_enabled": ["reviewww"],
        },
    )
    assert resp.status_code == 422


def test_put_rejects_out_of_range_top_k(client: TestClient):
    resp = client.put("/api/admin/settings/kb", json={"top_k": 99})
    assert resp.status_code == 422
