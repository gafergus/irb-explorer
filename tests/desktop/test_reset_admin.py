"""`--reset-admin` — the forgotten-password recovery path — against a
database migration 0028 changed underneath it.

Migration 0028 added `user_module_roles` and `super_admin_grants`, both FK'd
to `users.id` with no cascade. SQLite runs `PRAGMA foreign_keys=ON`
(db/session.py), so `delete(User)` alone now raises `IntegrityError` the
moment either table holds a row referencing that user — and
`user_module_roles` always does for a desktop admin: `create_local_admin`
grants `irb_review:admin` in the same transaction that creates the account.
This was not an edge case; it broke the recovery path for every install.

These tests exercise `desktop.main._reset_admin` directly against a database
seeded with exactly what the coordinator asked for: module roles AND a
vendor grant.

**What these tests do NOT cover, and it is a known defect, not an
oversight.** They seed only the two tables migration 0028 added. On an
install whose admin has actually used the app, `delete(User)` still raises
`IntegrityError` — `Submission.analyst_user_id_fk`,
`Finding.analyst_user_id`, `Determination.decided_by`,
`KBDocument.uploaded_by`, `JurisdictionalCheck.analyst_user_id`,
`TriageClassification.analyst_user_id` and `AuditEvent.user_id_fk` all FK to
`users.id` and none cascade. A green run here means "0028 did not make it
worse", not "the recovery path works". The fix requires a product decision
about what happens to a submission whose analyst is deleted; see
`_reset_admin`'s docstring and design.md §16.10.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from desktop.main import _reset_admin
from db.models import (
    SuperAdminGrant,
    SystemAdmin,
    User,
    UserModuleRole,
    UserSession,
)
from db.session import SessionLocal


def _seed(*, with_vendor_grant: bool) -> None:
    """A desktop admin (which always holds a module role -- see module
    docstring) and, optionally, a vendor grant naming them as both the
    grantee and the granter (a local single-user install has nobody else)."""
    from auth import local as local_auth

    with SessionLocal() as session:
        admin = local_auth.create_local_admin("smeadmin", "s3cure-password", session)
        admin_id = admin.id

    if with_vendor_grant:
        with SessionLocal() as session:
            session.add(
                SuperAdminGrant(
                    user_id=admin_id,
                    granted_by=admin_id,
                    reason="vendor troubleshooting",
                    granted_at=datetime.utcnow(),
                    expires_at=datetime.utcnow() + timedelta(hours=8),
                )
            )
            session.commit()


def _counts() -> dict[str, int]:
    with SessionLocal() as s:
        return {
            "users": s.query(User).count(),
            "sessions": s.query(UserSession).count(),
            "module_roles": s.query(UserModuleRole).count(),
            "grants": s.query(SuperAdminGrant).count(),
            "system_admins": s.query(SystemAdmin).count(),
        }


def test_reset_admin_does_not_raise_with_a_module_role_present(tmp_path):
    """The guaranteed case: every desktop admin holds one the instant they
    exist, so this alone reproduces the regression migration 0028 caused."""
    _seed(with_vendor_grant=False)
    counts_before = _counts()
    assert counts_before["module_roles"] == 1  # precondition: the regression is live
    # And migration 0029's row, which `create_local_admin` writes in the same
    # transaction. Mutation: drop `delete(SystemAdmin)` from `_reset_admin` —
    # `system_admins.user_id` FKs `users.id` and does not cascade, so the
    # reset raises IntegrityError on every desktop install, exactly as it did
    # for `user_module_roles` after 0028.
    assert counts_before["system_admins"] == 1

    rc = _reset_admin(tmp_path)

    assert rc == 0
    assert _counts() == {
        "users": 0,
        "sessions": 0,
        "module_roles": 0,
        "grants": 0,
        "system_admins": 0,
    }


def test_reset_admin_does_not_raise_with_a_vendor_grant_present(tmp_path):
    """The coordinator's exact scenario: module roles AND a vendor grant."""
    _seed(with_vendor_grant=True)
    counts_before = _counts()
    assert counts_before["module_roles"] == 1
    assert counts_before["grants"] == 1

    rc = _reset_admin(tmp_path)

    assert rc == 0
    assert _counts() == {
        "users": 0,
        "sessions": 0,
        "module_roles": 0,
        "grants": 0,
        "system_admins": 0,
    }


def test_reset_admin_reopens_setup_through_the_real_app(monkeypatch, tmp_path):
    """End-to-end through the actual CLI-adjacent function and the real API,
    not just "no exception": setup must be reachable again afterward, which
    is the entire point of the recovery path.
    """
    from fastapi.testclient import TestClient

    from app import create_app

    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("IRB_DATA_DIR", str(tmp_path))
    client = TestClient(create_app())

    assert (
        client.post(
            "/api/desktop/setup-admin",
            json={"username": "smeadmin", "password": "s3cure-password"},
        ).status_code
        == 200
    )
    assert client.get("/api/desktop/status").json()["admin_exists"] is True

    rc = _reset_admin(tmp_path)
    assert rc == 0

    assert client.get("/api/desktop/status").json()["admin_exists"] is False
    # And the recovery path actually recovers: setup can run again.
    assert (
        client.post(
            "/api/desktop/setup-admin",
            json={"username": "newadmin", "password": "s3cure-password-2"},
        ).status_code
        == 200
    )
