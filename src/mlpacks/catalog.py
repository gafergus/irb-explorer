"""Load + validate the ML-pack catalog (corpus/ml_packs.yaml)."""

from __future__ import annotations

import platform
import sys

import yaml

from mlpacks.models import PackSpec
from resources import resource_root

CATALOG_FILE = resource_root() / "corpus" / "ml_packs.yaml"


def _platform_token() -> str:
    return f"{sys.platform}-{platform.machine()}"


def platform_matches(spec: PackSpec) -> bool:
    return spec.platform == "any" or spec.platform == _platform_token()


def load_catalog(*, include_all_platforms: bool = False) -> list[PackSpec]:
    if not CATALOG_FILE.exists():
        return []
    raw = yaml.safe_load(CATALOG_FILE.read_text()) or {}
    specs = [PackSpec.model_validate(p) for p in (raw.get("packs") or [])]
    if include_all_platforms:
        return specs
    return [s for s in specs if platform_matches(s)]


def get_spec(pack_id: str) -> PackSpec | None:
    """The entry for ``pack_id`` that fits this machine.

    Packs carrying native wheels ship one entry (and one URL + checksum) per
    platform, so an id can appear more than once; prefer the one that matches.
    """
    matches = [s for s in load_catalog(include_all_platforms=True) if s.id == pack_id]
    for spec in matches:
        if platform_matches(spec):
            return spec
    return matches[0] if matches else None
