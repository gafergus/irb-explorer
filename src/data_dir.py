"""Where this install's data lives, decided once for every caller.

The 2026-09 rename to VIA changed the on-disk directory name from
``IRB Explorer`` to ``VIA``. Every comment around that constant said the
opposite -- that the name was *kept* precisely so existing installs would
keep their key material and database -- so the intent was recorded and the
code did the other thing. Nothing failed loudly. An upgraded install simply
came up looking like a new one: no studies, no settings, no Anthropic key,
and no ML packs, which also drops the parser to the native backend without
saying so.

Reverting the constant would have been wrong in the other direction: anyone
who installed *after* the rename has real data under ``VIA``, and moving the
name back would orphan them to un-orphan the first group. Both populations
exist, so the name is resolved at runtime instead of asserted:

1. ``IRB_DATA_DIR`` wins outright. It is how the container, the desktop app
   and the test suite all point somewhere specific, and nothing here may
   second-guess it.
2. Otherwise the current name, if it holds a real install.
3. Otherwise a legacy name, if one does.
4. Otherwise the current name -- a machine with nothing on it is a new
   install, and new installs belong under the name the product has now.

**"A real install" means the identity files, not the directory.** The machine
this was found on had ``VIA/ml-packs/demopack`` and nothing else, while the
database, both keys and five ML packs sat under the old name. A directory that
merely exists proves nothing; ``settings.key`` and the database are what a
person leaves behind.

Nothing here creates anything. Asking where the data lives is a read --
`modules.registry.installed_root` depends on that, since a discovery that made
the directory would leave one behind on every machine that installs nothing.

Two directories are never merged. If both hold real installs the current one
is used and the legacy one is left exactly as it is: which of two databases is
the real one is not a question this can answer, and the wrong answer destroys
somebody's work.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

log = logging.getLogger(__name__)

#: The on-disk directory name this product uses now.
CURRENT_DATA_DIR_NAME = "VIA"

#: Names this product has used before, newest first.
LEGACY_DATA_DIR_NAMES: tuple[str, ...] = ("IRB Explorer",)

#: What a person leaves behind. The Fernet key that decrypts every setting and
#: the SQLite database -- either one means somebody has actually used this.
#: Deliberately NOT `ml-packs` or `modules`: a bare pack directory is created
#: by a probe, not by a person, and counting it masked the real install.
_INSTALL_MARKERS: tuple[str, ...] = ("settings.key", "irb_explorer.db")


def _mac_support_root() -> Path:
    return Path.home() / "Library" / "Application Support"


def _is_real_install(directory: Path) -> bool:
    return any((directory / marker).exists() for marker in _INSTALL_MARKERS)


def resolve_data_dir() -> Path:
    """The per-user data directory. Never created here."""
    override = os.environ.get("IRB_DATA_DIR")
    if override:
        return Path(override)

    if sys.platform != "darwin":
        # Everywhere else the data dir has always been explicit; there is no
        # rename to recover from and nothing to search for.
        return Path(os.environ.get("STORAGE_DIR", "./data"))

    support = _mac_support_root()
    current = support / CURRENT_DATA_DIR_NAME
    if _is_real_install(current):
        return current

    for legacy_name in LEGACY_DATA_DIR_NAMES:
        legacy = support / legacy_name
        if _is_real_install(legacy):
            log.info(
                "using the pre-rename data directory %s; it holds this "
                "install's database and keys",
                legacy,
            )
            return legacy

    return current
