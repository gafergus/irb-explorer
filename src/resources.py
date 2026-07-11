"""Resolve the root of bundled read-only resources.

The app reads several committed data trees at runtime — the regulatory
``corpus/``, the built ``frontend/dist``, the ``alembic/`` migrations, letter
templates, and ``src/web/static``. In development these sit under the repo
root; inside a frozen ``.app`` (PyInstaller) they are unpacked under
``sys._MEIPASS``. Modules should resolve those paths through
:func:`resource_root` instead of hard-coding ``Path(__file__).parents[N]`` so
they work both unpackaged and frozen.
"""

from __future__ import annotations

import sys
from pathlib import Path


def resource_root() -> Path:
    """Directory that holds the bundled resource trees.

    Frozen build → PyInstaller's ``_MEIPASS`` extraction dir. Dev/unpackaged →
    the repo root (parent of ``src/``).
    """
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[1]
