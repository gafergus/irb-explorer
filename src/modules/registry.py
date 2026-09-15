"""Find the modules whose code is present, and narrow that to the live ones.

**Discovery is a boot-time operation, deliberately.** It imports code, and
importing an installed pack's package runs whatever that package runs at
import. Doing it once while building the app is a startup cost with a stack
trace behind it; doing it per request would be that same cost, repeatedly, on
somebody's protocol review. `app.py` calls :func:`active` once and mounts what
it returns.

**Bundled beats installed, always.** If a release starts bundling what a
customer had installed as a pack, the release's copy is the supported one —
and, less politely, a directory somebody drops into the data dir named after a
bundled module cannot substitute its own code for it.

**A pack that will not import is skipped, not fatal.** The failure mode being
avoided is an install with a half-downloaded Consent pack that also cannot
serve IRB Review. The module is then simply absent, which is the same state as
"never installed" and the same state :func:`active` would produce anyway.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import pkgutil
import sys
from pathlib import Path

from archives import LEFTOVER_SUFFIXES
from auth.roles import Module
from data_dir import resolve_data_dir
from modules import ModuleDescriptor
from modules.entitlement import enabled_modules

log = logging.getLogger(__name__)

#: The attribute a module package must expose. One name, so "is this a module?"
#: is a question about the code rather than about the directory it sits in —
#: which is what lets `registry.py` and `entitlement.py` live in this same
#: package without being mistaken for modules.
DESCRIPTOR_ATTR = "DESCRIPTOR"

_BUNDLED_ROOT = Path(__file__).resolve().parent


def installed_root() -> Path:
    """Where module packs are installed — never inside the signed app bundle.

    Not created here. Reading what is installed is a read, and a discovery
    that made the directory would leave one behind on every machine that never
    installs anything.
    """
    override = os.environ.get("MODULES_DIR")
    if override:
        return Path(override)
    # Whichever directory this machine's install actually uses, so a module
    # pack installed before the 2026-09 rename is still discovered. Creates
    # nothing, which is why `resolve_data_dir` creates nothing either.
    return resolve_data_dir() / "modules"


#: Where an uninstall records itself. A hidden directory beside the packs, so
#: `_installed_descriptors` skips it for the same reason it skips every other
#: dot-name, and so the marker travels with the data dir rather than with the
#: database — "is this module's code reachable" is a filesystem fact.
_UNINSTALLED_DIR = ".uninstalled"


def _marker(module: Module) -> Path:
    return installed_root() / _UNINSTALLED_DIR / module.value


def is_uninstalled(module: Module) -> bool:
    """Whether an administrator removed this module.

    Separate from "there is no code": an INSTALLED module's uninstall really
    deletes its directory, and this marker would be redundant. It exists for
    the module whose code ships inside the release, which we cannot delete and
    must not pretend to — see :func:`mark_uninstalled`.
    """
    return _marker(module).exists()


def mark_uninstalled(module: Module) -> None:
    """Record that this module is removed, and make :func:`discover` mean it.

    A pack's uninstall deletes its directory and this changes nothing. A
    BUNDLED module has no directory to delete — its code is in the release, and
    deleting release files at runtime is impossible in the signed .app and
    wrong everywhere else. So the removal is made real in the only sense the
    institution can observe: the code stops being discoverable, nothing mounts,
    the endpoints 404, and the admin screen says "not installed".

    That the release still carries the bytes is OUR distinction, not theirs.
    """
    path = _marker(module)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("uninstalled")


def clear_uninstalled(module: Module) -> None:
    """Undo the marker. Called by `activation.activate` before it looks for
    code, because switching a module on is the statement that the institution
    has it — and for a pack, discovery will still find nothing until somebody
    reinstalls it, which is the honest outcome."""
    _marker(module).unlink(missing_ok=True)


def present() -> dict[Module, ModuleDescriptor]:
    """Every module whose code is reachable, BEFORE the removal marker.

    The distinction :func:`discover` cannot make, and the one the admin screen
    needs: "there is no code here" and "there is code here and an administrator
    took it out of service" are both `installed: false` to the institution, and
    only the second one can be switched back on with a click. Without this,
    a screen that hides Enable for the first case hides it for the second too —
    which is a dead end for a module whose code cannot be reinstalled from a
    pack because there is no pack, only a release.

    Nothing MOUNTS from this. `app.py` mounts :func:`active`, which is a subset
    of :func:`discover`, so a removed module still contributes no routes.
    """
    found = _installed_descriptors()
    found.update(_bundled_descriptors())
    return found


def discover() -> dict[Module, ModuleDescriptor]:
    """Every module whose code is present AND not removed.

    Says nothing about entitlement — see :func:`active`.

    The uninstall marker is applied HERE rather than only at the admin screen,
    so that "uninstalled" is one fact with one meaning: `app.py` mounts
    `active()`, which is a subset of this, so a removed module contributes no
    routes even if an entitlement row somehow said yes.
    """
    return {mod: desc for mod, desc in present().items() if not is_uninstalled(mod)}


def active() -> dict[Module, ModuleDescriptor]:
    """The modules that are both present and switched on.

    The conjunction is the point. Entitlement alone cannot mount what is not
    there (an operator enabling Consent before the image carrying it ships),
    and code alone must not go live unbought.
    """
    enabled = enabled_modules()
    if _first_run_pending():
        # A fresh install has no user and therefore no entitlement -- the row is
        # written when the first administrator is minted, from inside a request
        # this already-constructed app is serving. So on that launch the
        # baseline module would not be mounted, and the person who just created
        # their account would get 405 from the very product the nav advertised.
        # Found 2026-09-15 by walking the built bundle through first run.
        #
        # Treat the baseline as active until somebody exists. Nothing is exposed
        # (every route on it requires a session and there is nobody to hold
        # one) and nothing is written (the entitlement still comes from
        # `ensure_first_run_entitlement`, with a real actor on its audit row).
        # Once a user exists the ordinary rule is back in force, so an admin
        # who switches the module off gets what they asked for.
        from modules.activation import BASELINE_MODULE

        enabled = enabled | {BASELINE_MODULE}
    return {mod: desc for mod, desc in discover().items() if mod in enabled}


def _first_run_pending() -> bool:
    """True until the first user exists. Read, never cached: the answer
    changes once, mid-process, on the setup request."""
    from sqlalchemy import text

    from db.session import SessionLocal

    try:
        with SessionLocal() as session:
            return session.execute(text("SELECT COUNT(*) FROM users")).scalar() == 0
    except Exception:  # noqa: BLE001 -- a database that cannot answer is not first run
        return False


def _bundled_descriptors() -> dict[Module, ModuleDescriptor]:
    """Descriptors shipped inside `src/modules/`.

    An import failure here is NOT tolerated the way an installed pack's is: a
    bundled module that cannot import is a broken build, and swallowing it
    would ship an app that silently serves less than it claims.
    """
    found: dict[Module, ModuleDescriptor] = {}
    for info in pkgutil.iter_modules([str(_BUNDLED_ROOT)]):
        if info.name.startswith("_"):
            continue
        imported = importlib.import_module(f"{__package__}.{info.name}")
        descriptor = getattr(imported, DESCRIPTOR_ATTR, None)
        if isinstance(descriptor, ModuleDescriptor):
            found[descriptor.id] = descriptor
    return found


def _installed_descriptors() -> dict[Module, ModuleDescriptor]:
    """Descriptors under :func:`installed_root`, one package per module id."""
    root = installed_root()
    if not root.is_dir():
        return {}

    found: dict[Module, ModuleDescriptor] = {}
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith((".", "_")):
            continue
        if child.name.endswith(LEFTOVER_SUFFIXES):
            # `consent.staging` / `consent.previous`: an install that was
            # killed between `archives.install_archive`'s extract and its swap.
            # Debris, not a pack — and warning about it on every boot for the
            # rest of the install's life would train an operator to ignore the
            # warning that means something.
            log.debug("modules: skipping install debris %s", child.name)
            continue
        try:
            Module(child.name)
        except ValueError:
            # A pack for a module this release has never heard of, or a
            # directory that is not a pack at all. Data to read past.
            log.warning("modules: ignoring %s — not a known module id", child.name)
            continue
        descriptor = _load_installed(child)
        if descriptor is not None:
            found[descriptor.id] = descriptor
    return found


def _load_installed(package_dir: Path) -> ModuleDescriptor | None:
    """Import one installed package and return its descriptor, or None.

    Loaded by file location under a private module name rather than by putting
    `installed_root()` on `sys.path`: a pack directory named `consent` would
    otherwise claim the top-level name `consent` for the whole process, which
    is the same shadowing problem `PYTHONPATH=src` and the `telemetry` rename
    exist to avoid (see CLAUDE.md).
    """
    init = package_dir / "__init__.py"
    if not init.is_file():
        return None

    name = f"{__package__}._installed_{package_dir.name}"
    try:
        spec = importlib.util.spec_from_file_location(
            name, init, submodule_search_locations=[str(package_dir)]
        )
        if spec is None or spec.loader is None:
            return None
        imported = importlib.util.module_from_spec(spec)
        # Registered before exec so the package's own relative imports resolve.
        sys.modules[name] = imported
        spec.loader.exec_module(imported)
    except Exception:  # noqa: BLE001 — a broken pack must not stop the boot
        sys.modules.pop(name, None)
        log.warning(
            "modules: installed pack %s failed to import; treating it as absent",
            package_dir.name,
            exc_info=True,
        )
        return None

    descriptor = getattr(imported, DESCRIPTOR_ATTR, None)
    if not isinstance(descriptor, ModuleDescriptor):
        log.warning(
            "modules: installed pack %s exposes no %s; not a module",
            package_dir.name,
            DESCRIPTOR_ATTR,
        )
        return None
    if descriptor.id.value != package_dir.name:
        log.warning(
            "modules: installed pack %s declares id %s; refusing the mismatch",
            package_dir.name,
            descriptor.id.value,
        )
        return None
    return descriptor
