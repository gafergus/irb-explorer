"""Pydantic models for the ML-pack catalog + state."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, field_validator

from urls import ensure_scheme


class PackSpec(BaseModel):
    """One catalog entry (validated from corpus/ml_packs.yaml)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str = ""
    kind: str  # "parser" | "deid_model" | "asr" | "embedding_model"
    version: str
    size_bytes: int = 0
    platform: str = "any"  # "any" or a "<sys.platform>-<machine>" token
    url: str = ""
    sha256: str = ""  # empty ⇒ integrity check skipped
    import_check: str = ""  # module that should resolve once the pack is active

    @field_validator("url", mode="before")
    @classmethod
    def _supply_missing_scheme(cls, value: object) -> object:
        """`example.org/pack.tar` in the catalog should fetch over https.

        Without this, urllib raises "unknown url type" deep in the background
        install task, which surfaces to the admin only as a truncated error
        string on the pack card. Empty stays empty — it means "no URL".
        """
        return ensure_scheme(value) if isinstance(value, str) else value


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
