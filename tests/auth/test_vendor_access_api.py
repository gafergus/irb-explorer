"""Vendor access is granted by the institution, bounded, and loud."""

from datetime import datetime, timedelta

import pytest

from auth.roles import Module, ModuleRole

#: Vendor access moved behind `require_system_admin` on 2026-09-04. Granting
#: an outsider standing access to the install is not a module decision, and it
#: was reachable by an admin of any single module before the tier existed.
#: These tests are about the durations, the reason and the audit trail, so
#: they authenticate as the tier rather than re-litigating the gate — that is
#: `tests/auth/test_system_admin_scope.py`'s job, and
#: `test_a_module_admin_cannot_grant_vendor_access` below is the one line of
#: it that belongs here.
ADMIN = {Module.IRB_REVIEW: ModuleRole.ADMIN}


def _system(client_factory, **kw):
    return client_factory(module_roles={}, is_system_admin=True, **kw)


#: What each label MUST mean, spelled out here rather than imported from
#: `api/admin/vendor.py::_DURATIONS`. Importing the table would test that the
#: endpoint uses the table, which nobody doubts; the question is whether the
#: table says what the label says.
EXPECTED_DURATIONS = {
    "1h": timedelta(hours=1),
    "8h": timedelta(hours=8),
    "7d": timedelta(days=7),
}


@pytest.mark.parametrize("duration", sorted(EXPECTED_DURATIONS))
def test_the_allowed_durations_are_granted_for_the_length_they_name(
    client_factory, seeded_users, duration
):
    """201 was the whole assertion here, which is the easy half: a `7d` that
    granted seven HOURS passed, and the only person who would ever find out is
    the vendor whose access died six days early — or the institution whose
    "one hour" ran for a week.

    Mutation: change `_DURATIONS["7d"]` to `timedelta(hours=7)`. The status
    code is unchanged and this now fails.
    """
    c = _system(client_factory)
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "setup", "duration": duration},
    )
    assert resp.status_code == 201
    body = resp.json()
    granted = datetime.fromisoformat(body["granted_at"])
    expires = datetime.fromisoformat(body["expires_at"])
    assert expires - granted == EXPECTED_DURATIONS[duration]
    assert body["active"] is True


def test_an_unbounded_duration_is_refused(client_factory, seeded_users):
    """There is no "never expires" option, at the API as well as the schema."""
    c = _system(client_factory)
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "setup", "duration": "forever"},
    )
    assert resp.status_code == 422


def test_a_reason_is_required(client_factory, seeded_users):
    c = _system(client_factory)
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "", "duration": "1h"},
    )
    assert resp.status_code == 422


def test_a_whitespace_reason_is_not_a_reason(client_factory, seeded_users):
    """"Required and non-empty" is about the text, not about the byte count."""
    c = _system(client_factory)
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "   ", "duration": "1h"},
    )
    assert resp.status_code == 422


def test_an_analyst_cannot_grant_vendor_access(client_factory, seeded_users):
    c = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "setup", "duration": "1h"},
    )
    assert resp.status_code == 403


def test_a_vendor_cannot_extend_their_own_grant(client_factory, seeded_users):
    """Holding vendor access is not a way to keep holding it.

    The gate on this router is institution admin, and super-admin is
    deliberately not one: an elevation that can renew itself has no expiry
    in practice, whatever the column says.
    """
    c = client_factory(
        module_roles={}, is_super_admin=True, user_id=seeded_users["vendor"]
    )
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "more time", "duration": "7d"},
    )
    assert resp.status_code == 403


def test_granting_and_revoking_are_both_audited(client_factory, seeded_users):
    from db.models import AuditEvent
    from db.session import SessionLocal

    c = _system(client_factory)
    grant_id = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "why", "duration": "1h"},
    ).json()["id"]
    assert c.post(f"/api/admin/vendor/revoke/{grant_id}").status_code == 200

    with SessionLocal() as s:
        kinds = [
            e.event_type
            for e in s.query(AuditEvent)
            .filter(AuditEvent.event_type.like("auth.superadmin%"))
            .all()
        ]
    assert "auth.superadmin_granted" in kinds
    assert "auth.superadmin_revoked" in kinds


def test_the_reason_reaches_the_audit_payload(client_factory, seeded_users):
    """An unexplained grant is exactly what a security reviewer looks for."""
    from db.models import AuditEvent
    from db.session import SessionLocal

    c = _system(client_factory)
    c.post(
        "/api/admin/vendor/grant",
        json={
            "user_id": seeded_users["vendor"],
            "reason": "migrating the corpus",
            "duration": "8h",
        },
    )
    with SessionLocal() as s:
        event = (
            s.query(AuditEvent).filter_by(event_type="auth.superadmin_granted").one()
        )
    assert event.payload["reason"] == "migrating the corpus"


def test_the_grant_is_what_makes_someone_a_super_admin(client_factory, seeded_users):
    """The row IS the privilege — there is no second flag to set."""
    from auth.roles import is_super_admin

    c = _system(client_factory)
    c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "setup", "duration": "1h"},
    )
    assert is_super_admin(seeded_users["vendor"]) is True


def test_revoking_takes_the_privilege_away_without_deleting_the_row(
    client_factory, seeded_users
):
    """Revoked, not deleted: the trail keeps the fact that access existed."""
    from auth.roles import is_super_admin
    from db.models import SuperAdminGrant
    from db.session import SessionLocal

    c = _system(client_factory)
    grant_id = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "setup", "duration": "7d"},
    ).json()["id"]
    c.post(f"/api/admin/vendor/revoke/{grant_id}")

    assert is_super_admin(seeded_users["vendor"]) is False
    with SessionLocal() as s:
        row = s.get(SuperAdminGrant, grant_id)
    assert row is not None
    assert row.revoked_at is not None


def test_revoking_twice_is_idempotent(client_factory, seeded_users):
    """A retried or double-clicked revoke must not double-write the audit
    trail. Both calls return 200 with the same `revoked_at`, and exactly one
    `auth.superadmin_revoked` event exists -- not one describing a single
    revocation as if it happened twice.
    """
    from db.models import AuditEvent
    from db.session import SessionLocal

    c = _system(client_factory)
    grant_id = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "setup", "duration": "7d"},
    ).json()["id"]

    first = c.post(f"/api/admin/vendor/revoke/{grant_id}")
    second = c.post(f"/api/admin/vendor/revoke/{grant_id}")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["revoked_at"] == second.json()["revoked_at"]

    with SessionLocal() as s:
        events = (
            s.query(AuditEvent)
            .filter_by(event_type="auth.superadmin_revoked", user_id=seeded_users["admin"])
            .all()
        )
    matching = [e for e in events if e.payload.get("grant_id") == grant_id]
    assert len(matching) == 1


def test_revoking_an_unknown_grant_is_a_404(client_factory, seeded_users):
    c = _system(client_factory)
    assert c.post("/api/admin/vendor/revoke/no-such-grant").status_code == 404


def test_granting_to_an_unknown_user_is_a_404(client_factory, seeded_users):
    c = _system(client_factory)
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": "no-such-user", "reason": "setup", "duration": "1h"},
    )
    assert resp.status_code == 404


def test_the_grant_list_says_which_grants_are_live(client_factory, seeded_users):
    c = _system(client_factory)
    live = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "live one", "duration": "7d"},
    ).json()["id"]
    dead = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "dead one", "duration": "1h"},
    ).json()["id"]
    c.post(f"/api/admin/vendor/revoke/{dead}")

    rows = {r["id"]: r for r in c.get("/api/admin/vendor/grants").json()}
    assert rows[live]["active"] is True
    assert rows[dead]["active"] is False


def test_the_response_names_who_granted_it(client_factory, seeded_users):
    """`granted_by` is on the ORM row (NOT NULL) and was already computed at
    grant time; this pins that it also reaches the API response, not just the
    database. Deleting the `granted_by=row.granted_by` line in
    `_to_response` — or the field from `GrantResponse` — would leave the
    suite green everywhere else while the frontend's elevation banner
    silently lost the one thing design.md §6 requires it to say."""
    c = _system(client_factory, user_id=seeded_users["admin"])
    body = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "audit", "duration": "1h"},
    ).json()
    assert body["granted_by"] == seeded_users["admin"]

    listed = c.get("/api/admin/vendor/grants").json()
    assert listed[0]["granted_by"] == seeded_users["admin"]


def test_a_module_admin_cannot_grant_vendor_access(client_factory, seeded_users):
    """The gate this file's caller used to satisfy.

    An admin of every module is still not the institution for this purpose:
    standing outside access is an install decision. Mutation: mount
    `vendor_router` on `any_admin_router` in `api/admin/__init__.py`, or gate
    it on `require_any_module_admin`. This answers 201 and no grant row check
    below would notice.
    """
    from db.session import SessionLocal
    from db.models import SuperAdminGrant

    c = client_factory(
        module_roles={
            Module.IRB_REVIEW: ModuleRole.ADMIN,
            Module.CONSENT: ModuleRole.ADMIN,
        }
    )
    resp = c.post(
        "/api/admin/vendor/grant",
        json={
            "user_id": seeded_users["vendor"],
            "reason": "setup",
            "duration": "1h",
        },
    )
    assert resp.status_code == 403
    with SessionLocal() as session:
        assert session.query(SuperAdminGrant).count() == 0
