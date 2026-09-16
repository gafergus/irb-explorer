"""A fresh install must boot with IRB Review switched on.

Migration 0032 created `module_entitlements` and seeds nothing, and absence of
a row means OFF (`entitlement.is_enabled`). That was harmless only while
`src/app.py` mounted every router unconditionally; now that it mounts what
`registry.active()` returns, an install whose first administrator left no
entitlement behind is an install that serves no product at all. The mount loop
and this file are one change for that reason.

**Three paths mint a first administrator, and the plan named one.** All three
granted roles and stopped:

- `auth/local.py::create_local_admin` — the desktop app's first run.
- `api/auth.py::_claim_first_admin` — `POST /api/auth/setup`, the federated
  first-run door.
- `auth/bootstrap.py::maybe_grant_bootstrap_admin` — the lockout-recovery
  promotion, which reaches a user row through TWO doors of its own
  (`api/auth._provision_from_identity`, the callback, and
  `auth/dependency._get_or_create_user`, the bearer token). Both are wired,
  and both are asserted here: a fix applied to one door is not a fix.

**Through the activation layer, never `set_enabled`.** `set_enabled` writes no
audit event by design (`entitlement.py`'s docstring says why), so switching a
module on by calling it directly would flip the commercial control with
nothing in the trail. `test_first_run_is_recorded_in_the_audit_trail` is what
holds that.
"""

from __future__ import annotations

import pytest

from auth.roles import Module
from modules.entitlement import is_enabled

SETUP = {"email": "boss@uni.test", "password": "pw-that-is-long", "display_name": "B"}


def _module_enabled_events() -> list:
    from db.models import AuditEvent
    from db.session import SessionLocal

    with SessionLocal() as session:
        return [
            (e.event_type, e.user_id_fk, dict(e.payload or {}))
            for e in session.query(AuditEvent).all()
            if e.event_type.startswith("module.")
        ]


# --- path 1: the desktop app's local admin -----------------------------------



def _a_user_exists() -> None:
    """Take the install out of the first-run window.

    Since 2026-09-15 a database with NO users mounts the baseline module so the
    launch that creates the first administrator can also serve them (see
    `registry.active`). The rule these tests guard -- nothing entitled, nothing
    mounted -- applies once somebody exists, so give the install somebody.
    """
    from sqlalchemy import text

    from db.session import SessionLocal

    with SessionLocal() as s:
        s.execute(
            text(
                "INSERT INTO users (id, subject_id, email, display_name, role,"
                " created_at) VALUES ('u-guard','local:u-guard','g@x.edu','G',"
                "'user',CURRENT_TIMESTAMP)"
            )
        )
        s.commit()

def test_creating_the_local_admin_switches_irb_review_on() -> None:
    """Mutation: delete the `ensure_first_run_entitlement` call from
    `create_local_admin`. The desktop app then boots to an empty shell."""
    from auth.local import create_local_admin
    from db.session import SessionLocal

    assert is_enabled(Module.IRB_REVIEW) is False
    with SessionLocal() as session:
        create_local_admin("operator", "a-long-password", session)
    assert is_enabled(Module.IRB_REVIEW) is True


# --- path 2: POST /api/auth/setup --------------------------------------------


def test_the_setup_endpoint_switches_irb_review_on(mock_idp_client) -> None:
    """The plan's own case, and the only one it named.

    Mutation: drop the call from `_claim_first_admin`. A federated install
    then has an administrator and no product.
    """
    assert mock_idp_client.post("/api/auth/setup", json=SETUP).status_code == 201
    assert is_enabled(Module.IRB_REVIEW) is True


def test_a_fresh_install_serves_irb_review_over_http(
    mock_idp_client, client_factory
) -> None:
    """The whole point, end to end and through the mount loop.

    A client built AFTER setup — `create_app()` reads `registry.active()` at
    construction — must find IRB Review's routes there. Asserted as "not 404"
    against the route table rather than as a 200 body, because what the mount
    loop decides is whether the path exists at all.

    Mutations, either of which fails this: drop the first-run entitlement, or
    make `app.py` mount modules from `discover()` instead of `active()` (the
    second passes the 404 half below only by accident of nothing being
    disabled, and fails `test_a_fresh_install_with_no_entitlement_serves_no
    _module_routes`).
    """
    mock_idp_client.post("/api/auth/setup", json=SETUP)
    client = client_factory(is_system_admin=True)
    assert client.get("/api/studies").status_code != 404


def test_an_install_with_a_user_and_no_entitlement_serves_no_module_routes(
    client_factory,
) -> None:
    """The other half: nothing switched on, nothing mounted.

    Mutation: mount `discover()` instead of `active()` in `app.py`, or restore
    the unconditional `include_router` calls. Either serves IRB Review to an
    install that never bought it.

    A user is inserted first. With NO users the install is in its first-run
    window and mounts the baseline on purpose -- otherwise the launch that
    creates the first administrator answered 405 to them (found on the built
    bundle, 2026-09-15). The rule here is the one that applies after that.
    """
    _a_user_exists()
    client = client_factory(is_system_admin=True)
    assert client.get("/api/studies").status_code == 404


def test_the_install_wide_admin_surface_survives_every_module_being_off(
    client_factory,
) -> None:
    """`modules/irb_review.py` claims the install-wide admin router belongs to
    no module and stays mounted with everything off — otherwise an operator who
    disabled the last module could never switch one back on. Nothing asserted
    it until now.

    Mutation: add `admin_router` (or `any_admin_router`) to IRB Review's
    descriptor and remove its unconditional mount in `app.py`.
    """
    client = client_factory(is_system_admin=True)
    assert client.get("/api/admin/modules").status_code == 200


# --- path 3: the bootstrap promotion, through both of its doors --------------


@pytest.fixture
def bootstrap_email(monkeypatch: pytest.MonkeyPatch) -> str:
    email = "recovery@uni.test"
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", email)
    return email


def test_the_bearer_door_bootstrap_promotion_switches_irb_review_on(
    bootstrap_email,
) -> None:
    """`auth/dependency._get_or_create_user` — a token handed straight to the
    API. Mutation: wire only `api/auth.py`'s callback door and leave this one
    granting a role with no entitlement behind it."""
    from auth.dependency import _get_or_create_user

    _get_or_create_user({"sub": "oidc:recovery", "email": bootstrap_email})
    assert is_enabled(Module.IRB_REVIEW) is True


def test_the_callback_door_bootstrap_promotion_switches_irb_review_on(
    bootstrap_email,
) -> None:
    """`api/auth._provision_from_identity` — the browser's OIDC callback."""
    from api.auth import _provision_from_identity
    from auth.providers import ExternalIdentity
    from db.session import SessionLocal

    with SessionLocal() as session:
        _provision_from_identity(
            ExternalIdentity(subject_id="mock:recovery", email=bootstrap_email),
            session,
        )
    assert is_enabled(Module.IRB_REVIEW) is True


def test_a_sign_in_that_promotes_nobody_switches_nothing_on(
    bootstrap_email,
) -> None:
    """An ordinary person signing in is not a first run.

    Mutation: call the helper unconditionally in either bootstrap door rather
    than on the promotion. Every login on an install whose administrator
    deliberately disabled a module would then switch it back on.
    """
    from auth.dependency import _get_or_create_user

    _get_or_create_user({"sub": "oidc:nobody", "email": "someone.else@uni.test"})
    assert is_enabled(Module.IRB_REVIEW) is False


# --- what first run must NOT do ----------------------------------------------


def test_a_deliberately_disabled_module_is_not_switched_back_on(
    bootstrap_email, seeded_admin
) -> None:
    """"Never decided" and "decided against" are different states, and only the
    first is first run.

    The recovery promotion can fire on an install that already ran — a restored
    database, a hand-run DELETE — so the guard cannot be "is it off". It is
    "is there a row", which a disable leaves behind.

    Mutation: guard on `is_enabled(...)` instead of `entitlement_recorded(...)`.
    An administrator's deliberate decision is then undone by the next person to
    sign in.
    """
    from auth.dependency import _get_or_create_user
    from modules.activation import activate, deactivate

    activate(Module.IRB_REVIEW, actor_id=seeded_admin)
    deactivate(Module.IRB_REVIEW, actor_id=seeded_admin)

    _get_or_create_user({"sub": "oidc:recovery", "email": bootstrap_email})
    assert is_enabled(Module.IRB_REVIEW) is False


def test_first_run_does_not_switch_consent_on() -> None:
    """Baseline means IRB Review, not "every module in the enum". Consent is
    the module nobody bought until they do.

    Mutation: loop over `Module` in the first-run helper.
    """
    from auth.local import create_local_admin
    from db.session import SessionLocal

    with SessionLocal() as session:
        create_local_admin("operator", "a-long-password", session)
    assert is_enabled(Module.CONSENT) is False


def test_first_run_is_recorded_in_the_audit_trail() -> None:
    """It goes through `activation.activate`, so the trail says a module was
    enabled and by whom.

    Mutation: call `entitlement.set_enabled` directly. It writes no audit event
    by design, so the commercial control would flip with nothing in the trail —
    and this fails on an empty list.
    """
    from auth.local import create_local_admin
    from db.session import SessionLocal

    with SessionLocal() as session:
        user = create_local_admin("operator", "a-long-password", session)
        actor_id = user.id

    events = _module_enabled_events()
    assert [e[0] for e in events] == ["module.enabled"]
    assert events[0][1] == actor_id
    assert events[0][2]["module"] == Module.IRB_REVIEW.value
