"""Filesystem layout for installed ML packs (outside any signed bundle)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from mlpacks.models import PackSpec


def pack_root() -> Path:
    """User-writable root for installed packs — never inside the app bundle."""
    override = os.environ.get("MLPACKS_DIR")
    if override:
        base = Path(override)
    elif os.environ.get("IRB_DATA_DIR"):
        base = Path(os.environ["IRB_DATA_DIR"]) / "ml-packs"
    elif sys.platform == "darwin":
        # "IRB Explorer" is the pre-rename data-dir name, kept deliberately so
        # VIA still finds packs installed before the rename. See
        # desktop/main.py::DATA_DIR_NAME.
        base = Path.home() / "Library" / "Application Support" / "IRB Explorer" / "ml-packs"
    else:
        base = Path(os.environ.get("STORAGE_DIR", "./data")) / "ml-packs"
    base.mkdir(parents=True, exist_ok=True)
    return base


def pack_id_dir(spec: PackSpec) -> Path:
    return pack_root() / spec.id


def pack_dir(spec: PackSpec) -> Path:
    """Version-scoped install dir; multiple versions can coexist."""
    return pack_id_dir(spec) / spec.version


def complete_marker(spec: PackSpec) -> Path:
    return pack_dir(spec) / ".complete"


def error_file(spec: PackSpec) -> Path:
    return pack_id_dir(spec) / "error.txt"


def progress_file(spec: PackSpec) -> Path:
    """Percent-complete of an in-flight download, for the admin UI to poll."""
    return pack_id_dir(spec) / "progress.txt"
