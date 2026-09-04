"""The shell exists to be the thing that gets installed.

A module system with exactly one always-present module exercises none of its own
machinery: nothing migrates under its own chain, nothing mounts, nothing is
refused. These tests are that coverage; the shell is the vehicle.

**What is deliberately NOT here.** The plan drove every case through
`client_factory` against `/api/consent/status` and `/api/modules`. Both need
`src/app.py` to mount routers from `registry.active()` and to serve a nav
endpoint — and that is Task 8's work, which must land in one piece with the
first-run change that enables IRB Review. Three separate paths mint the first
admin and none touches entitlement today, so a fresh install has IRB Review
disabled and is saved only by `app.py` mounting unconditionally; converting
`app.py` here and stopping would break every fresh install.

So the mount decision is asserted where it is actually made — `registry.active()`
— and the router's own behaviour is asserted by mounting the descriptor's
routers on a throwaway app, which is precisely what Task 8 will make `app.py`
do. Nothing here presumes how that loop is written.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from auth.roles import Module, ModuleRole
from modules.activation import activate, deactivate
from modules.registry import active, discover

IRB_ANALYST = {Module.IRB_REVIEW: ModuleRole.ANALYST}
CONSENT_ANALYST = {Module.CONSENT: ModuleRole.ANALYST}


@pytest.fixture
def mounted_client() -> Callable[..., TestClient]:
    """A client over an app mounting exactly what `active()` returns.

    The loop is three lines and it is Task 8's to own in `src/app.py`; running
    it here proves the descriptor and its gate without pre-empting that change.
    """

    def _make(*, module_roles=None, is_system_admin: bool = False) -> TestClient:
        from auth.dependency import AuthUser, get_current_user

        app = FastAPI()
        for descriptor in active().values():
            for router in descriptor.routers:
                app.include_router(router)
        user = AuthUser(
            id="test-user",
            subject_id="test:test-user",
            email="test-user@example.test",
            module_roles=module_roles or {},
            is_system_admin=is_system_admin,
        )
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app)

    return _make


# --- the module itself ------------------------------------------------------


def test_consent_ships_bundled_with_a_chain_of_its_own() -> None:
    """IRB Review's `migrations_dir` is None because its tables predate the
    module system. Consent's is not — it is the module that proves a pack can
    own schema."""
    descriptor = discover()[Module.CONSENT]
    assert descriptor.display_name == "Consent"
    assert descriptor.migrations_dir is not None
    assert (descriptor.migrations_dir / "c001_consent_shell.py").is_file()


def test_the_shell_contributes_one_router_and_one_nav_entry() -> None:
    descriptor = discover()[Module.CONSENT]
    assert [r.prefix for r in descriptor.routers] == ["/api/consent"]
    assert [(n.label, n.path) for n in descriptor.nav] == [("Consent", "/consent")]


def test_the_shell_owns_exactly_one_table(seeded_admin, db_engine) -> None:
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    tables = sa.inspect(db_engine).get_table_names()
    assert [t for t in tables if t.startswith("consent_")] == ["consent_documents"]
    # And its chain records its head somewhere that is not core's.
    assert "alembic_version_consent" in tables


def test_the_shell_takes_no_consent_product_decisions() -> None:
    """Drafting, contactability auditing and non-compliance wait for documents
    that have not arrived. A shell that guessed at them would read as a
    requirement later, so the table has four columns and nothing reads it."""
    migration_source = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "modules"
        / "consent"
        / "migrations"
        / "c001_consent_shell.py"
    ).read_text()
    for guess in ("contactab", "non_compliance", "noncompliance", "draft_status"):
        assert guess not in migration_source.lower()


def test_the_chain_directory_is_carried_into_the_frozen_bundle() -> None:
    """Version scripts are read off the filesystem, and inside the signed .app
    this package lives in the PYZ archive where no such directory exists.
    Without the spec entry, activating Consent works in dev and fails only in
    the notarized build — the most expensive place to find out."""
    spec = (Path(__file__).resolve().parents[2] / "IRB Explorer.spec").read_text()
    assert (
        '("src/modules/consent/migrations", "src/modules/consent/migrations")' in spec
    )


# --- install -> migrate -> enable -> disable -> re-enable --------------------


def test_a_disabled_module_is_not_in_active() -> None:
    """Entitlement is what decides, and a fresh install has no row — so the
    module ships present and off."""
    assert Module.CONSENT in discover()
    assert Module.CONSENT not in active()


def test_activating_then_deactivating_then_reactivating(seeded_admin, db_engine) -> None:
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert Module.CONSENT in active()

    deactivate(Module.CONSENT, actor_id=seeded_admin)
    assert Module.CONSENT not in active()

    activate(Module.CONSENT, actor_id=seeded_admin)
    assert Module.CONSENT in active()
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()


def test_a_failed_activation_leaves_consent_out_of_active(
    failing_installed_module, seeded_admin
) -> None:
    """The whole ordering argument, at the layer `app.py` will read: a module
    whose migrations did not apply is not something the app mounts."""
    with pytest.raises(RuntimeError):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert Module.CONSENT not in active()


# --- what the router does once it is mounted --------------------------------


def test_a_disabled_module_mounts_nothing_at_all(mounted_client) -> None:
    """404 because there is no route, not because a check refused — which is
    what makes the 404 honest rather than a message an attacker can distinguish
    from a real one."""
    client = mounted_client(module_roles=CONSENT_ANALYST)
    assert client.get("/api/consent/status").status_code == 404


def test_an_enabled_module_serves_its_member(mounted_client, seeded_admin) -> None:
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    client = mounted_client(module_roles=CONSENT_ANALYST)
    response = client.get("/api/consent/status")
    assert response.status_code == 200
    assert response.json() == {"module": "consent", "state": "shell"}


def test_an_irb_analyst_is_404d_on_consent(mounted_client, seeded_admin) -> None:
    """The per-module role model, exercised by two real modules. 404 and not
    403: an institution that did not buy Consent must not learn it exists from
    an error code, and 403 would say it does."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    client = mounted_client(module_roles=IRB_ANALYST)
    assert client.get("/api/consent/status").status_code == 404


def test_a_system_admin_reaches_consent_without_holding_a_role(
    mounted_client, seeded_admin
) -> None:
    """The waterfall. The 404 rule hides what an institution bought from people
    who should not learn it; the person who administers the install is not one
    of them."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    client = mounted_client(module_roles={}, is_system_admin=True)
    assert client.get("/api/consent/status").status_code == 200


def test_disabling_unmounts_the_route_again(mounted_client, seeded_admin) -> None:
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert mounted_client(module_roles=CONSENT_ANALYST).get(
        "/api/consent/status"
    ).status_code == 200

    deactivate(Module.CONSENT, actor_id=seeded_admin)
    assert mounted_client(module_roles=CONSENT_ANALYST).get(
        "/api/consent/status"
    ).status_code == 404


def test_nav_comes_from_the_modules_the_install_actually_runs(seeded_admin) -> None:
    """Nav lives on the descriptor, not in the frontend, so a disabled module
    cannot leave a link to a route that 404s. Task 9 turns this into an
    endpoint; the fact it will read is here."""
    assert [n.path for d in active().values() for n in d.nav] == []

    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert [n.path for d in active().values() for n in d.nav] == ["/consent"]
