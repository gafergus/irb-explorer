"""The shell exists to be the thing that gets installed.

A module system with exactly one always-present module exercises none of its own
machinery: nothing migrates under its own chain, nothing mounts, nothing is
refused. These tests are that coverage; the shell is the vehicle.

**These were assertions against a throwaway app until Task 8.** They mounted
`active()`'s routers on a `FastAPI()` built in this file, because `src/app.py`
had no mount loop to exercise — Task 7 could not build one without also
landing the first-run entitlement, or every fresh install would have booted
with IRB Review disabled. Both landed together, so these now go through
`client_factory`, which builds the REAL app: what they assert is the app's own
mounting decision rather than a fixture's imitation of it.

The distinction that made the conversion worth doing: a disabled module answers
**404 because nothing is mounted**, not 403 from a check that refused. Against a
hand-built app that was a property of the test; against `create_app()` it is a
property of the product.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa

from auth.roles import Module, ModuleRole
from modules.activation import activate, deactivate
from modules.registry import active, discover

IRB_ANALYST = {Module.IRB_REVIEW: ModuleRole.ANALYST}
CONSENT_ANALYST = {Module.CONSENT: ModuleRole.ANALYST}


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


def test_a_disabled_module_mounts_nothing_at_all(client_factory) -> None:
    """404 because there is no route, not because a check refused — which is
    what makes the 404 honest rather than a message an attacker can distinguish
    from a real one.

    The caller here is a Consent ANALYST: someone the gate would admit if the
    router were mounted, so a 403 from `require_module_member` cannot be what
    produces this. Mutation: mount `discover()` instead of `active()` in
    `app.py` and this becomes a 200.
    """
    client = client_factory(module_roles=CONSENT_ANALYST)
    assert client.get("/api/consent/status").status_code == 404


def test_an_enabled_module_serves_its_member(client_factory, seeded_admin) -> None:
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    client = client_factory(module_roles=CONSENT_ANALYST)
    response = client.get("/api/consent/status")
    assert response.status_code == 200
    assert response.json() == {"module": "consent", "state": "shell"}


def test_an_irb_analyst_is_404d_on_consent(client_factory, seeded_admin) -> None:
    """The per-module role model, exercised by two real modules. 404 and not
    403: an institution that did not buy Consent must not learn it exists from
    an error code, and 403 would say it does.

    Note this 404 comes from the OTHER mechanism — the module IS mounted here,
    and `require_module_member` refuses with 404 rather than 403. The two
    answers agree on purpose: whichever reason applies, a caller cannot tell an
    absent module from one they may not enter.
    """
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    client = client_factory(module_roles=IRB_ANALYST)
    assert client.get("/api/consent/status").status_code == 404


def test_a_system_admin_reaches_consent_without_holding_a_role(
    client_factory, seeded_admin
) -> None:
    """The waterfall. The 404 rule hides what an institution bought from people
    who should not learn it; the person who administers the install is not one
    of them."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    client = client_factory(module_roles={}, is_system_admin=True)
    assert client.get("/api/consent/status").status_code == 200


def test_disabling_unmounts_the_route_again(client_factory, seeded_admin) -> None:
    """A new client is a new `create_app()`, which is exactly the restart the
    admin API tells the caller a change needs."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert client_factory(module_roles=CONSENT_ANALYST).get(
        "/api/consent/status"
    ).status_code == 200

    deactivate(Module.CONSENT, actor_id=seeded_admin)
    assert client_factory(module_roles=CONSENT_ANALYST).get(
        "/api/consent/status"
    ).status_code == 404


def test_nav_comes_from_the_modules_the_install_actually_runs(
    client_factory, seeded_admin
) -> None:
    """Nav lives on the descriptor and reaches the frontend as data, so a
    disabled module cannot leave a link to a route that 404s.

    Asserted at `GET /api/modules` — the endpoint the frontend actually reads
    — rather than at `active()`, which would prove the descriptor and not the
    wiring. Mutation: have `api/modules.py` list `discover()` instead of
    `active()`, and Consent appears in nav on an install that never bought it.
    """
    client = client_factory(module_roles=CONSENT_ANALYST)
    assert client.get("/api/modules").json() == []

    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    listed = client_factory(module_roles=CONSENT_ANALYST).get("/api/modules").json()
    assert [m["id"] for m in listed] == ["consent"]
    assert listed[0]["nav"] == [{"label": "Consent", "path": "/consent"}]
