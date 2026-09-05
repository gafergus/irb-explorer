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

from auth.roles import Module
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
    data_dir = os.environ.get("IRB_DATA_DIR")
    if data_dir:
        return Path(data_dir) / "modules"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "IRB Explorer" / "modules"
    return Path(os.environ.get("STORAGE_DIR", "./data")) / "modules"


def discover() -> dict[Module, ModuleDescriptor]:
    """Every module whose code is present, bundled or installed.

    Says nothing about entitlement — see :func:`active`.
    """
    found = _installed_descriptors()
    found.update(_bundled_descriptors())
    return found


def active() -> dict[Module, ModuleDescriptor]:
    """The modules that are both present and switched on.

    The conjunction is the point. Entitlement alone cannot mount what is not
    there (an operator enabling Consent before the image carrying it ships),
    and code alone must not go live unbought.
    """
    enabled = enabled_modules()
    return {mod: desc for mod, desc in discover().items() if mod in enabled}


def bundled_ids() -> set[Module]:
    """The modules whose code ships inside this release.

    A public answer to a question the admin surface has to ask and cannot
    infer: `uninstall` removes an installed pack's directory, and a bundled
    module has no such directory — its code is in the release and is still
    there, still discoverable, afterwards. `api/admin/modules.py` refuses the
    removal rather than performing one that cannot do what its name says.
    """
    return set(_bundled_descriptors())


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
