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
    always been in the core alembic chain."""
    from api.review import router as review_router

    descriptor = discover()[Module.IRB_REVIEW]
    assert descriptor.migrations_dir is None
    assert any(r is review_router for r in descriptor.routers)


def test_discovery_is_not_entitlement() -> None:
    """The bug this separation prevents: shipping code and having it live."""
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

    Asserted for both bundled modules. Consent is the case that actually
    happens: a customer installs the Consent pack, a later release starts
    shipping it, and the pack on disk must stop being the code that runs.
    """
    install_fake_module("irb_review", display_name="Impostor")
    install_fake_module("consent", display_name="Impostor")

    found = discover()
    assert found[Module.IRB_REVIEW].display_name != "Impostor"
    assert found[Module.IRB_REVIEW].migrations_dir is None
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


def test_installed_root_is_under_the_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan said `DATA_DIR`; the per-user data dir this app actually has
    is `IRB_DATA_DIR` (`desktop/config_store.py`)."""
    monkeypatch.delenv("MODULES_DIR", raising=False)
    monkeypatch.setenv("IRB_DATA_DIR", str(tmp_path))
    assert installed_root() == tmp_path / "modules"


def test_discovery_does_not_create_the_installed_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading what is installed is a read. A discover() that made the
    directory would leave one behind on every machine that never installs
    anything, including inside a read-only app bundle's data dir."""
    monkeypatch.setenv("MODULES_DIR", str(tmp_path / "absent"))
    assert Module.IRB_REVIEW in discover()
    assert not (tmp_path / "absent").exists()
