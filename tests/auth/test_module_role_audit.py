"""Granting a role is an authority change, so it leaves a trace -- and a
login that changes nothing leaves the human grantor alone.

Both halves matter because a federated login now calls `grant_module_role`
on every sign-in with whatever the claims say. Without the first half, the
one event a security reviewer would look for ("when did they become an
admin, and who decided?") is missing from a hash-chained audit trail built
precisely to answer it. Without the second, every login rewrites the row and
buries that answer under a stream of identical events -- and erases the
attribution of the person who actually made the grant.

The assertions read `audit_events` and `user_module_roles` back out of the
database rather than watching for a call, because the row is the artifact
that has to survive.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from auth.roles import Module, ModuleRole, grant_module_role, roles_for
from db.models import AuditEvent, User, UserModuleRole, UserRole
from db.session import SessionLocal

ROLE_EVENTS = ("auth.module_role_granted", "auth.module_role_changed")


def _user(email: str = "a@uni.test") -> str:
    with SessionLocal() as session:
        row = User(subject_id=f"mock:{email}", email=email, role=UserRole.USER)
        session.add(row)
        session.commit()
        return row.id


def _role_events(user_id: str | None = None) -> list[AuditEvent]:
    with SessionLocal() as session:
        stmt = select(AuditEvent).where(AuditEvent.event_type.in_(ROLE_EVENTS))
        if user_id is not None:
            stmt = stmt.where(AuditEvent.user_id == user_id)
        # `seq` is the hash chain's total order — the order these events
        # actually happened in, not a timestamp that can tie.
        return list(session.scalars(stmt.order_by(AuditEvent.seq)).all())


def _grant_row(user_id: str, module: Module) -> UserModuleRole:
    with SessionLocal() as session:
        return session.scalar(
            select(UserModuleRole)
            .where(UserModuleRole.user_id == user_id)
            .where(UserModuleRole.module == module.value)
        )


def test_a_new_grant_is_recorded():
    user_id = _user()
    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ANALYST, session=session
        )
        session.commit()

    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ANALYST}
    events = _role_events(user_id)
    assert [e.event_type for e in events] == ["auth.module_role_granted"]
    assert events[0].payload == {
        "module": "irb_review",
        "role": "analyst",
        "previous_role": None,
        "source": "admin",
    }


def test_a_changed_role_says_what_it_replaced():
    """`previous_role` is the whole point: "became an admin" and "was already
    an admin" are different facts, and only one of them is a privilege
    escalation somebody has to be able to see."""
    user_id = _user()
    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ANALYST, session=session
        )
        session.commit()
    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session, source="idp"
        )
        session.commit()

    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}
    events = _role_events(user_id)
    assert [e.event_type for e in events] == [
        "auth.module_role_granted",
        "auth.module_role_changed",
    ]
    assert events[1].payload == {
        "module": "irb_review",
        "role": "admin",
        "previous_role": "analyst",
        "source": "idp",
    }


def test_regranting_the_same_role_touches_nothing_and_says_nothing():
    """The case that runs on every single federated login.

    A human granted this admin role. The IdP then agrees with it, forever,
    once per sign-in. If that rewrote the row, `granted_by` would name nobody
    and `granted_at` would say "most recent login" -- and the event stream
    would carry one identical row per login, which is how a real change gets
    lost.
    """
    granter_id = _user("boss@uni.test")
    user_id = _user()
    with SessionLocal() as session:
        grant_module_role(
            user_id,
            Module.IRB_REVIEW,
            ModuleRole.ADMIN,
            session=session,
            granted_by=granter_id,
        )
        session.commit()
    before = _grant_row(user_id, Module.IRB_REVIEW)

    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session, source="idp"
        )
        session.commit()

    after = _grant_row(user_id, Module.IRB_REVIEW)
    assert after.id == before.id
    assert after.role == "admin"
    assert after.granted_by == granter_id, "a login erased the human grantor"
    assert after.granted_at == before.granted_at
    assert [e.event_type for e in _role_events(user_id)] == [
        "auth.module_role_granted"
    ], "the re-grant that changed nothing wrote an event anyway"


def test_a_grant_in_another_module_is_its_own_event():
    """One role per person per module, so the events are per module too."""
    user_id = _user()
    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ANALYST, session=session
        )
        grant_module_role(user_id, Module.CONSENT, ModuleRole.ADMIN, session=session)
        session.commit()

    modules = [e.payload["module"] for e in _role_events(user_id)]
    assert sorted(modules) == ["consent", "irb_review"]


# --- `source` names the door the grant came through --------------------------


def test_the_first_local_admin_says_setup():
    from auth.local import create_local_admin

    with SessionLocal() as session:
        user = create_local_admin("admin", "correct horse battery", session)

    events = _role_events(user.id)
    assert [e.payload["source"] for e in events] == ["setup"]
    assert events[0].payload["role"] == "admin"


def test_the_bootstrap_admin_says_bootstrap(monkeypatch):
    from auth.bootstrap import maybe_grant_bootstrap_admin

    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "boss@uni.test")
    user_id = _user("boss@uni.test")
    with SessionLocal() as session:
        user = session.get(User, user_id)
        assert maybe_grant_bootstrap_admin(user, session) is True
        session.commit()

    assert [e.payload["source"] for e in _role_events(user_id)] == ["bootstrap"]


def test_a_federated_login_says_idp(settings_store):
    """The call site that made all of this urgent: claims, on every sign-in."""
    from api.auth import _provision_from_identity
    from auth.providers import ExternalIdentity

    settings_store.put_auth_group_map({"irb-admins": "irb_review:admin"})
    with SessionLocal() as session:
        user = _provision_from_identity(
            ExternalIdentity(
                subject_id="s-1",
                email="analyst@uni.test",
                display_name="A Analyst",
                groups=["irb-admins"],
            ),
            session,
        )
        user_id = user.id

    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}
    events = _role_events(user_id)
    assert [(e.event_type, e.payload["source"]) for e in events] == [
        ("auth.module_role_granted", "idp")
    ]
    # `granted_by` is null and the event is what says why: no person granted
    # this, the directory did.
    assert _grant_row(user_id, Module.IRB_REVIEW).granted_by is None


def test_a_federated_login_cannot_demote_the_last_admin(settings_store):
    """The bypass this fix closes.

    `_provision_from_identity` calls `grant_module_role` on every sign-in
    with whatever `map_groups` says the directory claims mean, with no
    route and no `require_module_admin` gate anywhere in the loop. Before
    the fix, a directory group reassignment that mapped to a lower role
    could demote the module's only admin unconditionally -- an institution
    could lock itself out of its own install by editing a group, with
    nobody at a keyboard to refuse it. The safer default: refuse the
    demotion, keep the person admin, and say so in the audit trail.
    """
    from api.auth import _provision_from_identity
    from auth.providers import ExternalIdentity

    settings_store.put_auth_group_map({"irb-admins": "irb_review:admin"})
    with SessionLocal() as session:
        user = _provision_from_identity(
            ExternalIdentity(
                subject_id="s-2",
                email="boss@uni.test",
                display_name="Boss",
                groups=["irb-admins"],
            ),
            session,
        )
        user_id = user.id
    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}

    # The directory reassigns this person's group to one mapped to analyst.
    # Applied unconditionally, this would strip the only irb_review admin.
    settings_store.put_auth_group_map({"irb-analysts": "irb_review:analyst"})
    with SessionLocal() as session:
        _provision_from_identity(
            ExternalIdentity(
                subject_id="s-2",
                email="boss@uni.test",
                display_name="Boss",
                groups=["irb-analysts"],
            ),
            session,
        )

    # Still admin: sign-in did not fail, and the directory alone could not
    # strip the institution's last administrator.
    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}
    with SessionLocal() as s:
        event = s.scalars(
            select(AuditEvent)
            .where(AuditEvent.event_type == "auth.module_role_lockout_refused")
            .where(AuditEvent.user_id == user_id)
        ).one()
    assert event.payload == {
        "module": "irb_review",
        "role": "admin",
        "source": "idp",
        "attempted": "grant",
    }


@pytest.mark.parametrize(
    "source", ["idp", "bootstrap", "setup", "admin"]
)
def test_every_source_value_reaches_the_payload_verbatim(source):
    """`source` is a closed vocabulary classified safe for redacted exports
    (src/audit/redact.py). If a value stops arriving intact, the export's
    classification is describing something that no longer happens."""
    user_id = _user(f"{source}@uni.test")
    with SessionLocal() as session:
        grant_module_role(
            user_id,
            Module.CONSENT,
            ModuleRole.ANALYST,
            session=session,
            source=source,
        )
        session.commit()

    assert _role_events(user_id)[0].payload["source"] == source


# ---------------------------------------------------------------------------
# Scope: a module admin can read the record of staffing their own module
# ---------------------------------------------------------------------------


def test_a_staffing_event_is_scoped_to_the_module_it_names():
    """The module admin who makes a grant must be able to read it back.

    `require_any_module_admin` opens the Users screen to a module admin and
    `api/admin/users.py::_must_administer` decides per module which rows they
    may touch — so an IRB Review admin can staff IRB Review. Scoped to
    `install` (which is where the whole `auth.` prefix sat until 2026-09-04)
    the resulting event was readable by a system administrator only: the
    person who performed the action could not see the record of it, nor of
    anyone else's staffing of the module they administer.
    `visible_scopes` filters on this column, so the scope IS the visibility.

    Mutation: remove `auth.module_role_granted` (or `_changed`, `_revoked`)
    from `MODULE_FROM_PAYLOAD` in `src/audit/scope.py`. This fails; the
    grant, the payload and the chain are all unchanged, so nothing else does.
    """
    user_id = _user()
    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ANALYST, session=session
        )
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session
        )
        session.commit()

    events = _role_events(user_id)
    assert [e.event_type for e in events] == list(ROLE_EVENTS)
    assert [e.scope for e in events] == [Module.IRB_REVIEW.value] * 2


def test_a_staffing_event_scope_is_always_a_real_module():
    """`audit/scope.py` cannot import `Module` (an import cycle — see its
    docstring), so the spelling is asserted here instead.

    A scope no `Module` has is matched by no reader: the row would be
    invisible to everyone but a system administrator, which is fail-closed
    but silent. This is what makes "the payload names the module" a checked
    claim rather than a hope about payloads.

    Mutation: have `grant_module_role` write `module.name` (`IRB_REVIEW`)
    instead of `module.value` into the payload.
    """
    valid = {m.value for m in Module}
    for module in Module:
        user_id = _user(f"{module.value}@uni.test")
        with SessionLocal() as session:
            grant_module_role(
                user_id, module, ModuleRole.ANALYST, session=session
            )
            session.commit()
        events = _role_events(user_id)
        assert events, module
        assert events[-1].scope == module.value
        assert events[-1].scope in valid
