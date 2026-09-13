"""Activate installed ML packs by inserting them onto sys.path at startup.

Must run before any lazy ``import docling`` / ``spacy.load(...)`` fires — the
desktop bootstrap calls this first, and it is safe/idempotent everywhere.
"""

from __future__ import annotations

import sys

from mlpacks.catalog import load_catalog
from mlpacks.paths import complete_marker, pack_dir


def activate_installed_packs() -> list[str]:
    """Put every completed pack on sys.path, IN CATALOG ORDER. Returns the ids.

    Packs vendor their own copies of shared dependencies, so when two are
    installed the one earlier on `sys.path` decides which version everything
    sees. That makes catalog order a real decision rather than a listing:
    `docling-parser` is first because its bundled `transformers` carries the
    tightest pin (`tokenizers>=0.22.0,<=0.23.0`), and the version it ships
    satisfies the embedding and dictation packs too.

    `sys.path.insert(0, d)` in a loop REVERSED that -- each insert went ahead
    of the previous, so the last pack in the catalog ended up first on the
    path. Found 2026-09-13 on an install with docling, whisper and the
    embedding pack side by side: `embed-bge-small` (tokenizers 0.23.1) won,
    docling's transformers read the metadata, found a version outside its pin,
    and every PDF failed to parse. Nothing was wrong with either pack.
    """
    activated: list[str] = []
    roots: list[str] = []
    for spec in load_catalog():
        if not complete_marker(spec).exists():
            continue
        d = str(pack_dir(spec))
        if d not in sys.path and d not in roots:
            roots.append(d)
        activated.append(spec.id)
    # One slice assignment rather than a loop of inserts: it preserves the
    # order of `roots` instead of inverting it, and it is why this function
    # can be called twice without shuffling what the first call decided.
    sys.path[:0] = roots
    return activated
