"""Activate installed ML packs by inserting them onto sys.path at startup.

Must run before any lazy ``import docling`` / ``spacy.load(...)`` fires — the
desktop bootstrap calls this first, and it is safe/idempotent everywhere.
"""

from __future__ import annotations

import sys

from mlpacks.catalog import load_catalog
from mlpacks.paths import complete_marker, pack_dir


def activate_installed_packs() -> list[str]:
    """Insert every completed pack dir on sys.path. Returns the ids activated."""
    activated: list[str] = []
    for spec in load_catalog():
        if not complete_marker(spec).exists():
            continue
        d = str(pack_dir(spec))
        if d not in sys.path:
            sys.path.insert(0, d)
        activated.append(spec.id)
    return activated
