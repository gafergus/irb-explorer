"""What modules exist, where their packs live, and which checksum is pinned.

The ML-pack catalog (`corpus/ml_packs.yaml`, `mlpacks/catalog.py`) is the
precedent and this follows it deliberately: id, version, download URL, pinned
SHA-256, loaded through a Pydantic model with ``extra="forbid"`` so a catalog
that has grown a field nobody implemented is a load error rather than a silent
default.

**Three sources, in one order, and the order is the point.**

1. The **cached remote catalog** (`<modules dir>/.catalog.yaml`), written by
   :func:`refresh_catalog` from :func:`catalog_url`. This is how the vendor
   lists a new module or re-points a download without shipping a release.
2. The **bundled catalog** (`corpus/module_catalog.yaml`), the release's own
   answer, and the only one an air-gapped install ever has.

A cache that will not parse is skipped rather than fatal — the same posture
`registry.py` takes toward a pack that will not import. A catalog is a list of
things to offer; a corrupt one must not take the admin screen down with it,
because that screen is also how the administrator switches a module back on.

**The catalog is not an entitlement and confers nothing.** Everything in it is
listed to every administrator (see `api/admin/modules.py`), including modules
the institution has not bought. Whether a module RUNS is
`entitlement.is_enabled` AND code on disk, and `app.py` mounts
`registry.active()` — which never reads this file.
"""

from __future__ import annotations

import logging
import urllib.request
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from resources import resource_root
from urls import ensure_scheme

log = logging.getLogger(__name__)

#: The release's own catalog. Vendor-owned, release-managed.
BUNDLED_CATALOG = resource_root() / "corpus" / "module_catalog.yaml"

#: How much of a remote catalog we will read. A catalog is a few kilobytes of
#: YAML; a cap keeps a hostile or broken URL from streaming a disk full before
#: anything gets to validate it.
MAX_CATALOG_BYTES = 256 * 1024


class ModulePackSpec(BaseModel):
    """One catalog entry: what the module is called and how to get it.

    ``extra="forbid"`` so a field we have not implemented is a load error at
    the top of the screen rather than a default nobody chose. ``version``,
    ``url`` and ``sha256`` are all allowed to be empty, and each empty value
    means something different: no published pack, no download, no pin. Only the
    last one is a refusal (see `modules/pack.py`) — an unpinned URL install is
    arbitrary code execution against the institution's own install.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str = ""
    version: str = ""
    url: str = ""
    sha256: str = ""
    size_bytes: int = 0

    @field_validator("url", mode="before")
    @classmethod
    def _supply_missing_scheme(cls, value: object) -> object:
        """`example.org/pack.tgz` in the catalog should fetch over https.

        Same reason as `mlpacks.models.PackSpec`: without it urllib raises
        "unknown url type" deep inside a background install and the admin sees
        a truncated string on a card.
        """
        return ensure_scheme(value) if isinstance(value, str) else value

    @property
    def url_installable(self) -> bool:
        """Whether the Download control may be offered at all."""
        return bool(self.url and self.sha256)


def cache_file() -> Path:
    """Where a refreshed catalog is cached — beside the packs it describes.

    Imported lazily from the registry to keep this module free of the import
    cycle `registry` → `entitlement` → `db` drags in; the path is a filesystem
    fact and `installed_root()` is where every other module-pack file lives.
    """
    from modules.registry import installed_root

    return installed_root() / ".catalog.yaml"


def catalog_url() -> str:
    """The live catalog's URL, or "" if this install refreshes from nothing.

    ``MODULE_CATALOG_URL`` wins over the bundled value so an institution can
    point at an internal mirror — and so an air-gapped install can be pointed
    at nothing at all, which is what an empty string means.
    """
    import os

    override = os.environ.get("MODULE_CATALOG_URL")
    if override is not None:
        return override.strip()
    return str(_read(BUNDLED_CATALOG).get("catalog_url") or "").strip()


def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        log.warning("modules: catalog at %s is unreadable; ignoring it", path)
        return {}


def _parse(raw: dict) -> list[ModulePackSpec]:
    return [ModulePackSpec.model_validate(m) for m in (raw.get("modules") or [])]


def load_catalog() -> list[ModulePackSpec]:
    """Every module the vendor offers, cached-remote first, bundled otherwise."""
    for path in (cache_file(), BUNDLED_CATALOG):
        raw = _read(path)
        if not raw:
            continue
        try:
            specs = _parse(raw)
        except Exception:  # noqa: BLE001 — a bad catalog must not blank the screen
            log.warning("modules: catalog at %s did not validate; ignoring it", path)
            continue
        if specs:
            return specs
    return []


def get_spec(module_id: str) -> ModulePackSpec | None:
    for spec in load_catalog():
        if spec.id == module_id:
            return spec
    return None


def refresh_catalog() -> list[ModulePackSpec]:
    """Fetch :func:`catalog_url`, validate it, and cache it. Returns the specs.

    Validation happens **before** the cache is written, so a catalog that does
    not parse leaves the previous one in place — the same
    validate-then-replace rule `archives.install_archive` follows one layer
    down, for the same reason: a refresh that breaks the module screen is worse
    than a refresh that did not happen.
    """
    url = catalog_url()
    if not url:
        raise ValueError(
            "This install has no module catalog URL, so there is nothing to "
            "refresh from. Set MODULE_CATALOG_URL, or install from a file."
        )
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310
        body = response.read(MAX_CATALOG_BYTES + 1)
    if len(body) > MAX_CATALOG_BYTES:
        raise ValueError(f"the catalog at {url} is larger than {MAX_CATALOG_BYTES} bytes")

    raw = yaml.safe_load(body.decode("utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"the catalog at {url} is not a mapping")
    specs = _parse(raw)

    path = cache_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"modules": [s.model_dump() for s in specs]}))
    return specs
