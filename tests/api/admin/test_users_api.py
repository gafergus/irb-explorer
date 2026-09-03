"""/api/admin/users — list + role patch."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import AuditEvent, User, UserRole
from db.session import SessionLocal


@pytest.fixture(autouse=True)
def _admin_dev_user(monkeypatch):
    """The dev-path bootstrap promotes BOOTSTRAP_ADMIN_EMAIL to admin only
    when no admin exists yet. Tests that seed other admins must therefore
    prime the dev admin row before those seeds — easiest via the auth
    dependency itself."""
    monkeypatch.setenv("AUTH_ENABLED", "False")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    from auth.dependency import get_current_user

    get_current_user(authorization=None)  # primes the admin row


@pytest.fixture
def app() -> FastAPI:
    a = FastAPI()
    a.include_router(admin_router)
    return a


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def _add_user(email: str, role: UserRole = UserRole.USER) -> str:
    with SessionLocal() as s:
        u = User(subject_id=f"s-{email}", email=email, role=role)
        s.add(u)
        s.commit()
        return u.id


def test_list_users_returns_seeded_records(client: TestClient):
    _add_user("alice@e.com")
    _add_user("bob@e.com", role=UserRole.ADMIN)
    # The dev admin user is also created on first /api/admin/* hit
    resp = client.get("/api/admin/users")
    assert resp.status_code == 200
    rows = resp.json()
    emails = {r["email"] for r in rows}
    assert {"alice@e.com", "bob@e.com"} <= emails


def test_patch_role_promotes_user_to_admin(client: TestClient):
    uid = _add_user("alice@e.com", role=UserRole.USER)
    resp = client.patch(
        f"/api/admin/users/{uid}/role", json={"role": "admin"}
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "admin"

    with SessionLocal() as s:
        row = s.get(User, uid)
        assert row is not None
        assert row.role == "admin"


def test_patch_role_emits_audit_event(client: TestClient):
    uid = _add_user("alice@e.com")
    client.patch(f"/api/admin/users/{uid}/role", json={"role": "admin"})
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "auth.role_changed")
        ).all()
    assert any(
        ev.payload and ev.payload.get("target_user_id") == uid for ev in events
    )


def test_patch_role_404_for_unknown_user(client: TestClient):
    resp = client.patch(
        "/api/admin/users/no-such-id/role", json={"role": "admin"}
    )
    assert resp.status_code == 404


def test_admin_cannot_demote_themselves(app: FastAPI):
    """If the only admin demotes themselves, the institution gets locked
    out of the admin panel — guard against it."""
    uid = _add_user("solo-admin@dev.local", role=UserRole.ADMIN)

    def _self() -> AuthUser:
        return AuthUser(
            id=uid,
            subject_id=f"s-{uid}",
            email="solo-admin@dev.local",
            module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN},
        )

    app.dependency_overrides[get_current_user] = _self
    client = TestClient(app)
    resp = client.patch(f"/api/admin/users/{uid}/role", json={"role": "user"})
    assert resp.status_code == 400
    assert "demote" in resp.json()["detail"].lower()
