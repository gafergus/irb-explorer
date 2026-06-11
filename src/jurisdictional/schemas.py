"""Pydantic schemas for the jurisdictional gate runner.

`GateResultPayload` mirrors the JSON contract declared in each gate
prompt's `RESPONSE_SCHEMA_DESCRIPTION` (all three gates share the same
shape). Named to avoid clashing with the `db.models.GateResult` StrEnum.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class GateResultPayload(BaseModel):
    """One gate's parsed LLM output. Advisory only — see design.md §3.3."""

    model_config = ConfigDict(extra="forbid")

    result: Literal["yes", "no", "needs_review"]
    evidence_excerpt: str
    reasoning: str
    confidence: Literal["low", "medium", "high"]
