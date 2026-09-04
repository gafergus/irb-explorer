"""Granting and revoking a person's role in one module.

This is the surface `PATCH /api/admin/users/{id}/role` refused to be. Roles
live in `user_module_roles`, so a control that writes them has to write that
table — through `grant_module_role`, which is where the audit event and the
one-role-per-module rule already live.
"""

from __future__ import annotations

import sqlalchemy as sa

from auth.roles import Module, ModuleRole, roles_for
from db.models import AuditEvent, UserModuleRole
from db.session import SessionLocal

IRB_ADMIN = {Module.IRB_REVIEW: ModuleRole.ADMIN}


def _seed_role(user_id: str, module: Module, role: ModuleRole) -> None:
    """A role in the database, which is where the lockout guard counts."""
    from auth.roles import grant_module_role

    with SessionLocal() as s:
        grant_module_role(user_id, module, role, session=s, source="admin")
        s.commit()


def _url(user_id: str, module: Module) -> str:
    return f"/api/admin/users/{user_id}/modules/{module.value}"


def test_an_admin_grants_a_role_in_their_module(client_factory, seeded_users):
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    resp = c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "analyst"})
    assert resp.status_code == 200
    assert roles_for(seeded_users["vendor"]) == {Module.IRB_REVIEW: ModuleRole.ANALYST}


def test_granting_goes_through_grant_module_role(client_factory, seeded_users):
    """Which is what makes the audit event happen at all."""
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "analyst"})

    with SessionLocal() as s:
        event = s.scalars(
            sa.select(AuditEvent).where(
                AuditEvent.event_type == "auth.module_role_granted"
            )
        ).one()
    assert event.payload["module"] == "irb_review"
    assert event.payload["role"] == "analyst"
    assert event.payload["source"] == "admin"


def test_re_granting_a_different_role_is_a_change(client_factory, seeded_users):
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "analyst"})
    c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "admin"})

    assert roles_for(seeded_users["vendor"]) == {Module.IRB_REVIEW: ModuleRole.ADMIN}
    with SessionLocal() as s:
        event = s.scalars(
            sa.select(AuditEvent).where(
                AuditEvent.event_type == "auth.module_role_changed"
            )
        ).one()
    assert event.payload["previous_role"] == "analyst"


def test_revoking_actually_removes_the_access(client_factory, seeded_users):
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "analyst"})

    resp = c.delete(_url(seeded_users["vendor"], Module.IRB_REVIEW))
    assert resp.status_code == 200
    assert roles_for(seeded_users["vendor"]) == {}
    with SessionLocal() as s:
        rows = s.scalars(
            sa.select(UserModuleRole).where(
                UserModuleRole.user_id == seeded_users["vendor"]
            )
        ).all()
    assert rows == []


def test_revoking_is_audited(client_factory, seeded_users):
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "analyst"})
    c.delete(_url(seeded_users["vendor"], Module.IRB_REVIEW))

    with SessionLocal() as s:
        event = s.scalars(
            sa.select(AuditEvent).where(
                AuditEvent.event_type == "auth.module_role_revoked"
            )
        ).one()
    assert event.payload == {
        "module": "irb_review",
        "role": "analyst",
        "source": "admin",
    }


def test_revoking_a_role_nobody_holds_is_a_404(client_factory, seeded_users):
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    assert c.delete(_url(seeded_users["vendor"], Module.IRB_REVIEW)).status_code == 404


def test_granting_to_an_unknown_user_is_a_404(client_factory, seeded_users):
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    resp = c.put(_url("no-such-user", Module.IRB_REVIEW), json={"role": "analyst"})
    assert resp.status_code == 404


def test_an_unknown_module_is_refused(client_factory, seeded_users):
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    resp = c.put(
        f"/api/admin/users/{seeded_users['vendor']}/modules/payroll",
        json={"role": "analyst"},
    )
    assert resp.status_code == 422


def test_an_unknown_role_is_refused(client_factory, seeded_users):
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    resp = c.put(
        _url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "super_admin"}
    )
    assert resp.status_code == 422


def test_an_analyst_cannot_grant_roles(client_factory, seeded_users):
    c = client_factory(
        module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
        user_id=seeded_users["admin"],
    )
    resp = c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "admin"})
    assert resp.status_code == 403


def test_an_admin_of_one_module_cannot_staff_another(client_factory, seeded_users):
    """Install admin is admin of *something*, which is not admin of anything.

    An institution that bought both products has two administrations, and a
    Consent admin handing out IRB Review admin would erase the distinction
    per-module roles exist to draw.
    """
    c = client_factory(
        module_roles={Module.CONSENT: ModuleRole.ADMIN}, user_id=seeded_users["admin"]
    )
    resp = c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "admin"})
    assert resp.status_code == 403
    assert roles_for(seeded_users["vendor"]) == {}


# --- self-lockout ------------------------------------------------------------


def test_the_last_admin_of_a_module_cannot_revoke_themselves(
    client_factory, seeded_users
):
    """An institution must not be able to lock itself out of its own install."""
    _seed_role(seeded_users["admin"], Module.IRB_REVIEW, ModuleRole.ADMIN)
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])

    resp = c.delete(_url(seeded_users["admin"], Module.IRB_REVIEW))
    assert resp.status_code == 409
    assert roles_for(seeded_users["admin"]) == {Module.IRB_REVIEW: ModuleRole.ADMIN}


def test_the_last_admin_cannot_demote_themselves_either(client_factory, seeded_users):
    """Demotion is revocation wearing a different verb."""
    _seed_role(seeded_users["admin"], Module.IRB_REVIEW, ModuleRole.ADMIN)
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])

    resp = c.put(_url(seeded_users["admin"], Module.IRB_REVIEW), json={"role": "analyst"})
    assert resp.status_code == 409
    assert roles_for(seeded_users["admin"]) == {Module.IRB_REVIEW: ModuleRole.ADMIN}


def test_an_admin_who_is_not_the_last_one_may_step_down(client_factory, seeded_users):
    """The guard is about the last admin, not about self-service."""
    _seed_role(seeded_users["admin"], Module.IRB_REVIEW, ModuleRole.ADMIN)
    _seed_role(seeded_users["vendor"], Module.IRB_REVIEW, ModuleRole.ADMIN)
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])

    resp = c.delete(_url(seeded_users["admin"], Module.IRB_REVIEW))
    assert resp.status_code == 200
    assert roles_for(seeded_users["admin"]) == {}


def test_the_last_admin_of_the_other_module_is_not_the_question(
    client_factory, seeded_users
):
    """Lockout is counted per module, because admin is held per module."""
    _seed_role(seeded_users["admin"], Module.IRB_REVIEW, ModuleRole.ADMIN)
    _seed_role(seeded_users["admin"], Module.CONSENT, ModuleRole.ADMIN)
    _seed_role(seeded_users["vendor"], Module.CONSENT, ModuleRole.ADMIN)
    c = client_factory(
        module_roles={
            Module.IRB_REVIEW: ModuleRole.ADMIN,
            Module.CONSENT: ModuleRole.ADMIN,
        },
        user_id=seeded_users["admin"],
    )

    assert c.delete(_url(seeded_users["admin"], Module.CONSENT)).status_code == 200
    assert c.delete(_url(seeded_users["admin"], Module.IRB_REVIEW)).status_code == 409


def test_demoting_an_admin_to_analyst_is_fine_when_others_remain(
    client_factory, seeded_users
):
    _seed_role(seeded_users["admin"], Module.IRB_REVIEW, ModuleRole.ADMIN)
    _seed_role(seeded_users["vendor"], Module.IRB_REVIEW, ModuleRole.ADMIN)
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])

    resp = c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "analyst"})
    assert resp.status_code == 200
    assert roles_for(seeded_users["vendor"]) == {Module.IRB_REVIEW: ModuleRole.ANALYST}


# --- the retired endpoint stays retired --------------------------------------


def test_the_old_role_patch_is_still_refused(client_factory, seeded_users):
    """One way to change access, not two. `users.role` grants nothing."""
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    resp = c.patch(
        f"/api/admin/users/{seeded_users['vendor']}/role", json={"role": "admin"}
    )
    assert resp.status_code == 501


def test_no_route_constructs_a_module_role_row_directly():
    """`grant_module_role` is the only door, the same way `record_event` is.

    Constructing `UserModuleRole` in a route would skip the upsert, the
    audit event and the `source` provenance all at once — and none of those
    absences would fail a test that only checked the role landed.
    """
    import pathlib

    api = pathlib.Path(__file__).resolve().parents[2] / "src" / "api"
    offenders = [
        str(p) for p in api.rglob("*.py") if "UserModuleRole(" in p.read_text()
    ]
    assert offenders == []
