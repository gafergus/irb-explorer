"""Pydantic schema for the Stage 4 review-check runner.

`ReviewCheckPayload` mirrors the JSON contract declared in
`llm.prompts.check_shared.RESPONSE_SCHEMA_DESCRIPTION`. The `outcome`
Literal is pinned to the `ReviewOutcome` enum values by a test — the two
must never drift (the per-check pass/fail vocabulary, NOT the
required_docs complete/missing_* vocabulary, which is deterministic and
never parsed from an LLM payload).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ReviewCheckPayload(BaseModel):
    """One Stage 4 review check's parsed LLM output. Advisory only — the
    analyst dispositions every finding (design.md §3.3 constraint 3)."""

    model_config = ConfigDict(extra="forbid")

    outcome: Literal["pass", "fail_major", "fail_minor", "not_applicable"]
    finding_text: str
    evidence_excerpt: str
    reasoning: str
    confidence: Literal["low", "medium", "high"]
