"""Filesystem layout for installed ML packs (outside any signed bundle)."""

from __future__ import annotations

import os
from pathlib import Path

from data_dir import resolve_data_dir
from mlpacks.models import PackSpec


def pack_root() -> Path:
    """User-writable root for installed packs — never inside the app bundle."""
    override = os.environ.get("MLPACKS_DIR")
    if override:
        base = Path(override)
    else:
        # Whichever directory this machine's install actually uses -- which is
        # how packs installed before the 2026-09 rename are still found. The
        # comment here used to claim that outcome while the path hard-coded
        # the post-rename name, so on a pre-rename machine `retrieve()`
        # silently returned nothing at all. See `data_dir`.
        base = resolve_data_dir() / "ml-packs"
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
