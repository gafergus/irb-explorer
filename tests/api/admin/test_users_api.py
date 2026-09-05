"""/api/admin/users — listing works; the role patch refuses."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.admin import router as admin_router
from api.admin import any_admin_router
from auth.roles import Module, ModuleRole, grant_module_role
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
    """Both admin routers, because `/api/admin/users` now lives on the
    staffing one.

    A module admin has to be able to name their own module's analysts, so the
    Users routes moved off the system-admin router
    (`api/admin/__init__.py`); mounting only `admin_router` here answers 404
    for every path in this file.
    """
    a = FastAPI()
    a.include_router(admin_router)
    a.include_router(any_admin_router)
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


def test_list_users_carries_real_module_roles(client: TestClient):
    """`AdminUser` used to describe only the retired `users.role` column.

    The Users panel cannot show who holds real access, or offer a revoke
    control, if the list endpoint never says what `user_module_roles` holds
    for each person. A wrong implementation that keeps returning `{}` (or
    omits the field) would pass a test that only checks the field is
    *present* — it has to check the field matches what was actually
    granted, for more than one module, so a "the field exists but is always
    empty" stub fails it too.
    """
    uid = _add_user("alice@e.com")
    with SessionLocal() as s:
        grant_module_role(uid, Module.IRB_REVIEW, ModuleRole.ANALYST, session=s)
        grant_module_role(uid, Module.CONSENT, ModuleRole.ADMIN, session=s)
        s.commit()

    resp = client.get("/api/admin/users")
    assert resp.status_code == 200
    row = next(r for r in resp.json() if r["email"] == "alice@e.com")
    assert row["module_roles"] == {"irb_review": "analyst", "consent": "admin"}


def test_list_users_reports_no_module_roles_as_empty(client: TestClient):
    """A user with no grants at all must not be confused with one whose
    roles simply weren't fetched — both would otherwise render as `{}`, but
    only one of them is actually a "no access anywhere" user worth telling
    apart from a fetch bug that silently drops every row's roles."""
    _add_user("noaccess@e.com")
    resp = client.get("/api/admin/users")
    row = next(r for r in resp.json() if r["email"] == "noaccess@e.com")
    assert row["module_roles"] == {}


def test_patch_role_refuses_instead_of_pretending(client: TestClient):
    """The column it used to write no longer grants anything.

    Access lives in `user_module_roles` now. Writing `users.role` would let an
    admin watch a demotion "succeed" while the demoted person kept every
    grant they had — so the endpoint refuses in the open until the per-module
    grant surface replaces it.
    """
    uid = _add_user("alice@e.com", role=UserRole.USER)
    resp = client.patch(f"/api/admin/users/{uid}/role", json={"role": "admin"})
    assert resp.status_code == 501
    assert "per-module grants" in resp.json()["detail"]


def test_a_refused_role_patch_changes_nothing(client: TestClient):
    """Refusing has to mean refusing — no half-write, no audit event
    claiming a change that did not happen."""
    uid = _add_user("alice@e.com", role=UserRole.USER)
    client.patch(f"/api/admin/users/{uid}/role", json={"role": "admin"})

    with SessionLocal() as s:
        row = s.get(User, uid)
        assert row is not None
        assert row.role == "user"
        events = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "auth.role_changed")
        ).all()
    assert events == []


def test_the_refusal_does_not_depend_on_the_user_existing(client: TestClient):
    """Nothing is implemented, so there is nothing to look up first. A 404
    here would imply the endpoint still works for real users."""
    resp = client.patch(
        "/api/admin/users/no-such-id/role", json={"role": "admin"}
    )
    assert resp.status_code == 501
