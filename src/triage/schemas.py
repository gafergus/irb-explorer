"""Pydantic schemas for the Stage 3 triage runner.

`TriageResultPayload` mirrors the JSON contract declared in
`llm.prompts.triage_classifier.RESPONSE_SCHEMA_DESCRIPTION`. The
`review_type` Literal is pinned to `triage.document_requirements.REVIEW_TYPES`
by a test — the two must never drift.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class TriageResultPayload(BaseModel):
    """The classifier's parsed LLM output. Advisory only — see design.md §3.3."""

    model_config = ConfigDict(extra="forbid")

    review_type: Literal[
        "exempt",
        "expedited_other",
        "expedited_drug",
        "expedited_device",
        "convened_other",
        "convened_drug",
        "convened_device",
    ]
    subpart_b: bool
    subpart_c: bool
    subpart_d: bool
    evidence_excerpt: str
    reasoning: str
    confidence: Literal["low", "medium", "high"]
