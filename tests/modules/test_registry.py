"""Code presence and entitlement are two facts.

A module is active only when both hold -- which is what lets a pack install on
the desktop and an image update deliver the same module in a container, with
one rule covering both.

**Why the installed-pack tests reach `_installed_descriptors()`.** Consent
ships bundled from 2026-09-04 (`src/modules/consent/`), so BOTH module ids this
release knows are bundled, and bundled beats installed. `discover()` can
therefore no longer observe an installed pack for either of them -- which is
the bundled-wins rule working, not a gap. The claims those tests make are about
the installed half of discovery, so they are made against the installed half.
Asserting them through `discover()` after the change would have left four
tests that pass because a bundled descriptor answered, whatever the pack did.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from auth.roles import Module
from modules import ModuleDescriptor
from modules.entitlement import set_enabled
from modules.registry import (
    _installed_descriptors,
    active,
    discover,
    installed_root,
)


@pytest.fixture
def actor(seeded_users: dict[str, str]) -> str:
    return seeded_users["admin"]


def test_irb_review_is_discovered_without_being_installed() -> None:
    """It is bundled: its code is always present, switched on or off."""
    assert Module.IRB_REVIEW in discover()


def test_the_irb_review_descriptor_moved_no_files() -> None:
    """The whole affordability argument. Its descriptor hands back the very
    router objects `src/app.py` already mounts, from the very places they
    already live, and owns no migrations directory because its tables have
    always been in the core alembic chain.

    Asserted for every router the descriptor lists, not just one -- a single
    `review_router` check survives seven of the eight being re-created fresh
    instead of imported, which is the same "moved no files" promise broken
    for everything but Stage 4.
    """
    from api.admin import irb_router as admin_irb_router
    from api.determination import router as determination_router
    from api.feedback import router as feedback_router
    from api.jurisdictional import router as jurisdictional_router
    from api.review import router as review_router
    from api.studies import router as studies_router
    from api.submissions import router as submissions_router
    from api.triage import router as triage_router

    descriptor = discover()[Module.IRB_REVIEW]
    assert descriptor.migrations_dir is None
    expected_routers = [
        submissions_router,
        studies_router,
        jurisdictional_router,
        triage_router,
        review_router,
        determination_router,
        feedback_router,
        admin_irb_router,
    ]
    for expected in expected_routers:
        assert any(r is expected for r in descriptor.routers)


def test_discovery_is_not_entitlement() -> None:
    """The bug this separation prevents: shipping code and having it live.

    A user is inserted first: with none, the first-run window mounts the
    baseline on purpose (see `registry.active`, 2026-09-15). This rule is the
    one that applies once somebody is here.
    """
    from sqlalchemy import text

    from db.session import SessionLocal

    with SessionLocal() as s:
        s.execute(
            text(
                "INSERT INTO users (id, subject_id, email, display_name, role,"
                " created_at) VALUES ('u1','local:u1','u@x.edu','U','user',"
                "CURRENT_TIMESTAMP)"
            )
        )
        s.commit()
    assert Module.IRB_REVIEW in discover()
    assert Module.IRB_REVIEW not in active()


def test_an_entitled_module_becomes_active(actor: str) -> None:
    set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=actor)
    assert Module.IRB_REVIEW in active()


def test_disabling_takes_a_module_back_out_of_active(actor: str) -> None:
    """A disabled module's routers are never mounted, so its endpoints 404
    rather than 403 -- there is nothing there to refuse."""
    set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=actor)
    set_enabled(Module.IRB_REVIEW, enabled=False, actor_id=actor)
    assert Module.IRB_REVIEW not in active()


def test_an_entitled_module_with_no_code_is_not_active(
    actor: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Entitlement alone cannot mount what is not there.

    The container case in reverse: an operator enables Consent before the image
    carrying it has been deployed. The right answer is "not active", not a
    crash at request time.

    Both module ids ship bundled now, so "the image has not been deployed" is a
    state this release cannot otherwise reach -- which is exactly what the
    patch reproduces, and the only honest way left to reproduce it. The claim
    under test is `active()`'s conjunction, not discovery.
    """
    irb_only = {Module.IRB_REVIEW: discover()[Module.IRB_REVIEW]}
    monkeypatch.setattr("modules.registry._bundled_descriptors", lambda: irb_only)
    set_enabled(Module.CONSENT, enabled=True, actor_id=actor)
    assert Module.CONSENT not in discover()
    assert Module.CONSENT not in active()


def test_an_installed_module_is_discovered(fake_installed_module: Path) -> None:
    """`<data dir>/modules/` is the desktop route; a mounted volume is the
    container route. Both end in the same state."""
    assert Module.CONSENT in _installed_descriptors()


def test_an_installed_module_still_needs_entitlement(
    fake_installed_module: Path,
) -> None:
    assert Module.CONSENT not in active()


def test_a_bundled_module_wins_over_an_installed_one(
    install_fake_module: Callable[..., Path],
) -> None:
    """If a release starts bundling what a customer had installed, the
    release's copy is the supported one -- and an installed directory named
    after a bundled module cannot substitute its own code for it.

    `!= "Impostor"` would already pass if bundled-wins were dropped and
    "IRB Review" simply never lost a coin flip; asserting the exact bundled
    name plus router identity is what actually pins precedence rather than
    coincidence.

    Asserted for both bundled modules. Consent is the case that actually
    happens: a customer installs the Consent pack, a later release starts
    shipping it, and the pack on disk must stop being the code that runs.
    """
    from api.review import router as review_router

    install_fake_module("irb_review", display_name="Impostor")
    install_fake_module("consent", display_name="Impostor")

    found = discover()
    assert found[Module.IRB_REVIEW].display_name == "IRB Review"
    assert found[Module.IRB_REVIEW].migrations_dir is None
    assert any(r is review_router for r in found[Module.IRB_REVIEW].routers)
    assert found[Module.CONSENT].display_name == "Consent"
    assert found[Module.CONSENT].migrations_dir is not None


def test_a_directory_that_names_no_module_is_ignored(modules_root: Path) -> None:
    """Whatever else ends up in that directory -- a half-finished download, a
    `.DS_Store`, a pack for a module this release has never heard of -- is not
    a reason for the app to fail to start."""
    (modules_root / "not_a_module").mkdir()
    (modules_root / "notes.txt").write_text("hello")
    assert _installed_descriptors() == {}
    assert discover().keys() == {Module.IRB_REVIEW, Module.CONSENT}


def test_a_killed_install_leaves_debris_that_is_skipped_without_a_warning(
    modules_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`archives.install_archive` extracts to `<id>.staging` and swaps the
    outgoing tree to `<id>.previous`, cleaning both up on the way out of a
    successful install AND a failed one — but not out of a killed one, and a
    process can be killed mid-install.

    What was left behind is debris, and it used to be logged as "not a known
    module id" on every boot for the rest of the install's life. That is the
    warning that trains an operator to ignore warnings — the same line means
    "somebody dropped a pack here for a module you have never heard of", which
    is worth reading.

    Mutation: drop the `LEFTOVER_SUFFIXES` skip. `consent.staging` reaches
    `Module(child.name)`, raises `ValueError`, and warns forever. Mutation the
    other way: skip anything with a dot in it, and a genuinely unknown pack
    named `billing.pack` stops being reported at all — which is why the second
    half of this test still expects a warning.
    """
    import modules.registry as registry_module

    warnings: list[str] = []
    monkeypatch.setattr(
        registry_module.log,
        "warning",
        lambda msg, *args, **kwargs: warnings.append(msg % args if args else msg),
    )

    (modules_root / "consent.staging").mkdir()
    (modules_root / "consent.previous").mkdir()
    assert _installed_descriptors() == {}
    assert warnings == []

    (modules_root / "billing").mkdir()
    assert _installed_descriptors() == {}
    assert any("billing" in w for w in warnings)


def test_an_installed_package_that_will_not_import_is_skipped(
    modules_root: Path,
) -> None:
    """Fail-closed, and boot anyway. A broken pack must not stop the app
    starting, and must not substitute itself for the bundled copy either."""
    pkg = modules_root / "consent"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("import nonexistent_dependency\n")

    assert Module.CONSENT not in _installed_descriptors()
    found = discover()
    assert Module.IRB_REVIEW in found
    assert found[Module.CONSENT].display_name == "Consent"


def test_a_package_with_no_descriptor_is_not_a_module(modules_root: Path) -> None:
    pkg = modules_root / "consent"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("VERSION = '0.1.0'\n")
    assert Module.CONSENT not in _installed_descriptors()


def test_every_discovered_descriptor_is_filed_under_its_own_id(
    fake_installed_module: Path,
) -> None:
    """A descriptor claiming to be one module while filed under another would
    mount its routers under the wrong entitlement."""
    for module, descriptor in discover().items():
        assert isinstance(descriptor, ModuleDescriptor)
        assert descriptor.id == module


def test_a_descriptor_that_lies_about_its_id_is_refused(
    install_fake_module: Callable[..., Path],
) -> None:
    """The guard the test above cannot actually exercise on its own.

    `_installed_descriptors` files every descriptor under `descriptor.id`
    (`found[descriptor.id] = descriptor`), so "every entry is filed under its
    own id" is true *by construction* no matter what the mismatch guard does
    -- it would still pass with the guard deleted, as long as the fake pack's
    declared id happens to equal its directory name, which is all
    `install_fake_module` used to be able to produce.

    This is the case that actually distinguishes the guard: a pack sitting in
    a directory named `irb_review` (a name that passes the `Module(child.
    name)` check) whose `DESCRIPTOR.id` is actually `Module.CONSENT`. With the
    guard in place it is refused outright, so the installed layer holds
    nothing at all. Delete the guard and `_load_installed` hands back the
    mismatched descriptor, filed under an id it never earned.

    Asserted against `_installed_descriptors()` rather than `discover()`:
    Consent is bundled now, so `discover()` always contains it and bundled-wins
    would mask the mismatched pack either way. The guard's effect is only
    visible on the layer it guards.
    """
    install_fake_module("irb_review", declared_id="consent")
    assert _installed_descriptors() == {}


def test_a_directory_with_no_init_at_all_is_skipped_silently(
    install_fake_module: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Distinct from `test_an_installed_package_that_will_not_import_is_
    skipped`: that one has a real (broken) `__init__.py`, and is caught by
    the `except Exception` around `exec_module`, which logs a warning. A
    directory with no `__init__.py` at all is not a broken pack -- it may
    just be unrelated data sitting under a name `Module()` happens to
    recognize -- so `_load_installed`'s early return skips it before ever
    reaching the try/except, and logs nothing.

    Deleting that early return does not change *whether* the module is
    discovered: `spec.loader.exec_module` then raises `FileNotFoundError`
    reading the nonexistent file, the same `except Exception` catches it, and
    `_load_installed` still returns `None`. What changes is that this now
    logs "failed to import" about a pack that was never there to fail --
    which is what this test actually checks, by replacing `log.warning`
    rather than trusting log propagation (alembic's `fileConfig`, run by the
    `isolated_database` fixture ahead of every test, disables any logger that
    already existed when it ran, `modules.registry` included, so `caplog`
    silently sees nothing whichever way the guard goes).
    """
    import modules.registry as registry_module

    warnings: list[str] = []
    monkeypatch.setattr(
        registry_module.log,
        "warning",
        lambda msg, *args, **kwargs: warnings.append(msg),
    )

    install_fake_module("consent", skip_init=True)
    assert _installed_descriptors() == {}
    assert not any("failed to import" in w for w in warnings)


def test_installed_root_is_under_the_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan said `DATA_DIR`; the per-user data dir this app actually has
    is `IRB_DATA_DIR` (`desktop/config_store.py`)."""
    monkeypatch.delenv("MODULES_DIR", raising=False)
    monkeypatch.setenv("IRB_DATA_DIR", str(tmp_path))
    assert installed_root() == tmp_path / "modules"


def test_a_removed_module_leaves_discovery_but_not_presence(
    fake_installed_module: Path,
) -> None:
    """`present()` is `discover()` before the removal marker, and the two
    answers are what let the admin screen tell "nobody deployed this" from "an
    administrator removed this" — one needs a pack, the other needs a click.

    Nothing MOUNTS from `present()`: `app.py` mounts `active()`, which reads
    `discover()`, so a removed module still contributes no routes.

    Mutation: have `present()` apply the marker too (or have `discover()` skip
    it). The first pair of assertions collapses into the second, the screen
    loses the distinction, and removing the bundled module becomes a one-way
    door again.
    """
    from modules.registry import mark_uninstalled, present

    assert Module.IRB_REVIEW in present()
    assert Module.IRB_REVIEW in discover()

    mark_uninstalled(Module.IRB_REVIEW)

    assert Module.IRB_REVIEW in present()
    assert Module.IRB_REVIEW not in discover()
    assert Module.IRB_REVIEW not in active()


def test_discovery_does_not_create_the_installed_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading what is installed is a read. A discover() that made the
    directory would leave one behind on every machine that never installs
    anything, including inside a read-only app bundle's data dir."""
    monkeypatch.setenv("MODULES_DIR", str(tmp_path / "absent"))
    assert Module.IRB_REVIEW in discover()
    assert not (tmp_path / "absent").exists()
