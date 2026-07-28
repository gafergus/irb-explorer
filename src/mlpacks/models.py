"""Pydantic models for the ML-pack catalog + state."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class PackSpec(BaseModel):
    """One catalog entry (validated from corpus/ml_packs.yaml)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str = ""
    kind: str  # "parser" | "deid_model"
    version: str
    size_bytes: int = 0
    platform: str = "any"  # "any" or a "<sys.platform>-<machine>" token
    url: str = ""
    sha256: str = ""  # empty ⇒ integrity check skipped
    import_check: str = ""  # module that should resolve once the pack is active


class PackState(BaseModel):
    """Catalog entry + install status for the admin UI."""

    id: str
    name: str
    description: str
    kind: str
    version: str
    size_bytes: int
    platform: str
    url: str
    import_check: str
    installed: bool
    status: str  # available | downloading | installed | error
    error: str | None = None
    # URL install is only allowed when the catalog pins a checksum.
    url_installable: bool = False
    # Percent-complete while status == "downloading"; None otherwise.
    progress: int | None = None
