"""Granting and revoking a person's role in one module.

This is the surface `PATCH /api/admin/users/{id}/role` refused to be. Roles
live in `user_module_roles`, so a control that writes them has to write that
table — through `grant_module_role`, which is where the audit event and the
one-role-per-module rule already live.
"""

from __future__ import annotations

import sqlalchemy as sa

from auth.roles import LAST_ADMIN_DETAIL, Module, ModuleRole, roles_for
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


def test_revoking_is_visible_through_a_real_session_on_the_next_request(
    monkeypatch, tmp_path
):
    """The test above proves the row is gone. It cannot prove access is
    gone: `client_factory` overrides `get_current_user` directly, so the
    caller need not hold a real session at all.

    This walks the actual cookie path production uses instead
    (AUTH_MODE=local's `irb_session`, resolved fresh by
    `auth.dependency._user_from_session_cookie` -> `to_auth_user` ->
    `roles_for` on every single request, never cached) -- so a revoked
    grant has to be visible on the vendor's very next call, with no
    re-login in between, exactly the same guarantee
    `tests/auth/test_local_auth.py::test_an_expired_grant_does_not` proves
    for vendor grants. See `tests/api/test_desktop_setup.py` for the
    AUTH_MODE=local + cookie pattern this borrows.
    """
    from fastapi.testclient import TestClient

    from app import create_app
    from auth import local as local_auth
    from db.models import User

    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("IRB_DATA_DIR", str(tmp_path))
    app = create_app()
    admin_client = TestClient(app)
    vendor_client = TestClient(app)

    assert (
        admin_client.post(
            "/api/desktop/setup-admin",
            json={"username": "instadmin", "password": "s3cure-password"},
        ).status_code
        == 200
    )

    with SessionLocal() as s:
        vendor = User(
            subject_id="local:analystuser",
            email="analystuser@local",
            display_name="analystuser",
            institution="Local",
            role="user",
            username="analystuser",
            password_hash=local_auth.hash_password("also-s3cure-password"),
        )
        s.add(vendor)
        s.commit()
        vendor_id = vendor.id

    assert (
        admin_client.put(
            _url(vendor_id, Module.IRB_REVIEW), json={"role": "analyst"}
        ).status_code
        == 200
    )
    assert (
        vendor_client.post(
            "/api/auth/local/login",
            json={"username": "analystuser", "password": "also-s3cure-password"},
        ).status_code
        == 200
    )
    assert vendor_client.get("/api/auth/me").json()["module_roles"] == {
        "irb_review": "analyst"
    }
    # Real access, through a real gated business route
    # (`require_module_admin(Module.IRB_REVIEW)`, not this file's own
    # role-management endpoints): an analyst reaches IRB Review's KB and is
    # refused ADMINISTERING it. 403, not 404 -- `require_module_admin`
    # distinguishes "in the module but not an admin" from "not in the
    # module at all", which is exactly the distinction the next two calls
    # exercise across the revoke.
    assert vendor_client.get("/api/admin/kb/documents").status_code == 403

    assert admin_client.delete(_url(vendor_id, Module.IRB_REVIEW)).status_code == 200

    # Same cookie, no re-login: the SAME route that just said "you're in
    # this module but not its admin" now says there is no module here at
    # all -- proof the revoke reached a real authorization decision, not
    # only a row in the database.
    assert vendor_client.get("/api/auth/me").json()["module_roles"] == {}
    assert vendor_client.get("/api/admin/kb/documents").status_code == 404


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
        "revoked_by": seeded_users["admin"],
    }


def test_revoking_records_who_did_it(client_factory, seeded_users):
    """The gap this fix closes: before it, `user_id` on the event named only
    the person who LOST access, and the row that was the only other place
    the actor lived (`UserModuleRole.granted_by`) is deleted by the very
    revoke this event describes -- so "who revoked this administrator" was
    unanswerable from the database. `revoked_by` rides both the payload
    (asserted in `test_revoking_is_audited` above) and the real FK column,
    asserted here.
    """
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])
    c.put(_url(seeded_users["vendor"], Module.IRB_REVIEW), json={"role": "analyst"})
    c.delete(_url(seeded_users["vendor"], Module.IRB_REVIEW))

    with SessionLocal() as s:
        event = s.scalars(
            sa.select(AuditEvent).where(
                AuditEvent.event_type == "auth.module_role_revoked"
            )
        ).one()
        assert event.user_id_fk == seeded_users["admin"]
        # `user_id` still names the TARGET, matching grant_module_role's
        # convention -- so a role's grant and its revocation read as one
        # story about one person -- while `user_id_fk` names the actor.
        assert event.user_id == seeded_users["vendor"]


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


def test_the_lockout_refusal_names_the_module_that_would_go_admin_less(
    client_factory, seeded_users
):
    """The 409 body's `detail` is not just a status code — it is the
    sentence `UsersPanel.tsx` shows verbatim to the admin who tripped the
    guard (see `frontend/src/pages/admin/UsersPanel.test.tsx`'s "surfaces
    the server's own 409 explanation" test, which pins the same words on
    its own, separately-mocked, side of the boundary — there is no runtime
    that can share one literal between a Python backend and a TypeScript
    frontend test, so both sides hardcode it independently on purpose).

    The literal string below is deliberately retyped rather than built from
    `LAST_ADMIN_DETAIL.format(...)`: comparing the raised message against
    the very constant it was raised from would pass no matter how the
    wording changed, since both sides of the assertion move together. Only
    an independently-typed literal actually catches a wording change here —
    which is the whole point of a test meant to notice when the sentence an
    admin reads stops matching what ships.
    """
    _seed_role(seeded_users["admin"], Module.IRB_REVIEW, ModuleRole.ADMIN)
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])

    resp = c.delete(_url(seeded_users["admin"], Module.IRB_REVIEW))
    assert resp.status_code == 409
    assert resp.json()["detail"] == "irb_review would be left with no administrator."


def test_the_lockout_detail_constant_is_what_actually_ships(client_factory, seeded_users):
    """The companion to the test above: `LAST_ADMIN_DETAIL` is not a second,
    unread copy of the wording — it IS what `LastAdminError` raises with,
    which IS what the 409 body carries. If a future edit added a second
    inline string at the `raise` site instead of using the constant, this
    is what would catch the two drifting apart."""
    _seed_role(seeded_users["admin"], Module.IRB_REVIEW, ModuleRole.ADMIN)
    c = client_factory(module_roles=IRB_ADMIN, user_id=seeded_users["admin"])

    resp = c.delete(_url(seeded_users["admin"], Module.IRB_REVIEW))
    assert resp.json()["detail"] == LAST_ADMIN_DETAIL.format(module="irb_review")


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


#: Every way a route could write a `user_module_roles` row without going
#: through `grant_module_role`. `select` is deliberately absent: reading the
#: table is fine and `api/admin/users.py` does it.
_WRITING_CONSTRUCTS = frozenset(
    {"insert", "update", "delete", "bulk_insert_mappings", "bulk_update_mappings"}
)


def _module_role_writers() -> list[str]:
    """Files under `src/api/` that write `user_module_roles` themselves.

    AST rather than the substring `"UserModuleRole("` this used to grep for.
    That matched exactly one spelling — direct construction — and
    `insert(UserModuleRole).values(...)`, `update(UserModuleRole)` and
    `delete(UserModuleRole)` all walked straight past it while doing the same
    damage, which is the "one door" claim being asserted about the door's
    nameplate rather than the wall.

    Three spellings, because there are three. The third is legacy Query:
    `session.query(UserModuleRole).delete()` names the model in the RECEIVER
    and passes nothing to the `delete()` call at all, so both of the first two
    rules walk past it while it empties the table. It is caught by looking for
    the model anywhere in what `.delete()` / `.update()` was called ON.

    **What this still cannot see**, said plainly rather than left to be
    discovered: a receiver bound to a name first — `q = session.query(
    UserModuleRole)` on one line and `q.delete()` on another. Following that
    needs dataflow, not a syntax walk. It is a hole; it is a narrower one than
    the three spellings above, and unlike them it cannot be written by
    accident.
    """
    import ast
    import pathlib

    #: `.delete()` / `.update()` called on an expression that names the model.
    chained = {"delete", "update"}

    api = pathlib.Path(__file__).resolve().parents[2] / "src" / "api"
    offenders: set[str] = set()
    for path in api.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            constructed = name == "UserModuleRole"
            passed_to_a_write = name in _WRITING_CONSTRUCTS and any(
                isinstance(a, ast.Name) and a.id == "UserModuleRole"
                for a in node.args
            )
            chained_write = (
                isinstance(func, ast.Attribute)
                and name in chained
                and any(
                    isinstance(n, ast.Name) and n.id == "UserModuleRole"
                    for n in ast.walk(func.value)
                )
            )
            if constructed or passed_to_a_write or chained_write:
                offenders.add(f"{path.name}:{node.lineno}")
    return sorted(offenders)


def test_no_route_writes_a_module_role_row_directly():
    """`grant_module_role` is the only door, the same way `record_event` is.

    Writing `UserModuleRole` in a route would skip the upsert, the audit
    event, the last-admin guard and the `source` provenance all at once — and
    none of those absences would fail a test that only checked the role
    landed.

    Mutation: add `session.execute(insert(UserModuleRole).values(...))` to any
    route. The old substring grep saw nothing; this names the file and line.

    Second mutation: `UserModuleRole(user_id=..., module=..., role=...)`.

    Third mutation: `session.query(UserModuleRole).filter_by(...).delete()`,
    the legacy-Query spelling — verified 2026-09-05, and the one that passed
    this test until then. All three spellings are one rule and all three fail
    here.
    """
    assert _module_role_writers() == []
