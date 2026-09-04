"""Consent — a shell, on purpose, and the module system's only real subject.

**What this is for.** A module system whose only module is always present
exercises none of its own machinery: nothing installs, nothing migrates under
its own chain, nothing is refused for being switched off. This package is the
second module, so `activate → migrate → enable → disable → re-enable` runs
against a real descriptor with a real alembic chain instead of a test double.
`tests/modules/test_consent_shell.py` is that coverage; the shell is the
vehicle for it.

**No Consent product decisions are taken here.** Drafting consent documents,
auditing old consents for contactability, and non-compliance handling all wait
for documents that have not arrived. `consent_documents` has four columns and
no endpoint reads it, because a schema guessed now is a migration that has to
be undone later on installs that already ran it.

**Bundled, not installed.** The code ships inside the release, exactly as IRB
Review's does, and `module_entitlements` alone decides whether it runs. That is
the container story `modules/__init__.py` describes — an image update delivers
the code and the entitlement row was already there — and it is what makes
"disabled" the state a fresh install is in rather than "absent". A customer who
did not buy Consent has the code on disk and no row, which is off.

Because both module ids are now bundled, `registry.discover()` can no longer
observe an installed pack for either of them (bundled wins). The registry's
tests reach `registry._installed_descriptors()` for that reason — see the note
in `tests/modules/test_registry.py`.
"""

from __future__ import annotations

from pathlib import Path

from auth.roles import Module
from modules import ModuleDescriptor, NavEntry
from modules.consent.api import router
from resources import resource_root

#: This module's own alembic chain, under `alembic_version_consent`.
#:
#: Resolved through `resource_root()` for the same reason `modules/migrate.py`
#: resolves the shared `_alembic` env that way: alembic reads version scripts
#: off the filesystem, and in the frozen `.app` this package lives inside the
#: PYZ archive where `__file__` names no real directory. `IRB Explorer.spec`
#: therefore carries a `datas` entry for this directory, and
#: `tests/modules/test_consent_shell.py` holds the two together — without the
#: entry, activating Consent works in dev and fails only in the signed,
#: notarized bundle.
MIGRATIONS_DIR: Path = resource_root() / "src" / "modules" / "consent" / "migrations"

DESCRIPTOR = ModuleDescriptor(
    id=Module.CONSENT,
    display_name="Consent",
    routers=[router],
    nav=[NavEntry(label="Consent", path="/consent")],
    migrations_dir=MIGRATIONS_DIR,
)
