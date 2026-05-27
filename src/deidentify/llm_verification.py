"""Stage 2 of de-identification: LLM verification on the Presidio output.

Runs the prompt in :mod:`llm.prompts.phi_verification` against the redacted
text. On malformed output, retries once with a stricter prompt; after a second
failure, returns a result with `needs_human_review=True`.

On API errors (auth, rate limit, network, etc.) the verifier falls back to
the Presidio-only output and marks the document `needs_human_review=True`
with an explanatory `error_message`. The Presidio redaction is preserved —
de-id is degraded, not failed.

If `Settings.phi_llm_verification_enabled` is False, this module is a no-op
pass-through (per design.md §10 Q4 — the swap is local).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable

from pydantic import BaseModel, Field, ValidationError

from config import get_settings
from deidentify.presidio_pass import DeidResult, Span, _apply_redactions
from llm.client import LLMResult
from llm.client import call as llm_call
from llm.prompts.phi_verification import (
    PROMPT_ID,
    PROMPT_VERSION,
    SYSTEM,
    render_user_prompt,
)

log = logging.getLogger(__name__)


class LLMSpan(BaseModel):
    text: str
    type: str = "OTHER"
    reason: str = ""


class LLMSpanList(BaseModel):
    spans: list[LLMSpan] = Field(default_factory=list)


class VerificationResult(BaseModel):
    redacted_text: str
    presidio_spans: list[Span]
    llm_added_spans: list[Span]
    needs_human_review: bool = False
    llm_call_ids: list[str] = Field(default_factory=list)
    error_message: str | None = None
    """Populated when the LLM verifier could not complete (API error, repeated
    parse failure, etc.). Surfaced into ``Document.deid_error`` by the pipeline
    so the analyst sees why the verifier didn't run."""


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def verify_with_llm(
    presidio_result: DeidResult,
    *,
    submission_id: str | None = None,
    model: str | None = None,
    call_fn: Callable[..., LLMResult] | None = None,
) -> VerificationResult:
    """Run the LLM verification pass on a Presidio output.

    `call_fn` lets tests inject a stub — defaults to :func:`llm.client.call`.
    """
    settings = get_settings()

    if not settings.phi_llm_verification_enabled:
        return VerificationResult(
            redacted_text=presidio_result.redacted_text,
            presidio_spans=list(presidio_result.spans),
            llm_added_spans=[],
            needs_human_review=False,
        )

    runner = call_fn or llm_call
    chosen_model = model or settings.phi_verification_model
    chosen_provider = settings.phi_verification_provider
    call_ids: list[str] = []
    api_error: Exception | None = None

    for attempt, strict in enumerate((False, True)):
        user_prompt = render_user_prompt(presidio_result.redacted_text, strict=strict)
        try:
            result = runner(
                provider=chosen_provider,
                prompt_id=PROMPT_ID,
                prompt_version=PROMPT_VERSION,
                model=chosen_model,
                system=SYSTEM,
                messages=[{"role": "user", "content": user_prompt}],
                submission_id=submission_id,
                sections_referenced=None,
            )
        except Exception as exc:
            # Auth, rate-limit, network, or any other call-site failure.
            # Retrying with the strict prompt won't fix an auth error and is
            # unlikely to help with most others; the audit row was still
            # written by llm.client.call before it raised, so the failure is
            # already in the trail. Fall back to Presidio-only.
            log.warning(
                "LLM verification call failed (attempt %d/2): %s",
                attempt + 1,
                exc,
            )
            api_error = exc
            break

        call_ids.append(result.llm_call_id)
        parsed = _try_parse(result.text)
        if parsed is not None:
            additional = _spans_from_llm(presidio_result.redacted_text, parsed)
            re_redacted = _apply_redactions(presidio_result.redacted_text, additional)
            # Note: redacted_text already had Presidio markers; we're now
            # wrapping LLM-found substrings inside that already-redacted text.
            return VerificationResult(
                redacted_text=re_redacted,
                presidio_spans=list(presidio_result.spans),
                llm_added_spans=additional,
                needs_human_review=False,
                llm_call_ids=call_ids,
            )

    error_message = _format_error(api_error) if api_error is not None else (
        "LLM verifier returned malformed output twice"
    )
    return VerificationResult(
        redacted_text=presidio_result.redacted_text,
        presidio_spans=list(presidio_result.spans),
        llm_added_spans=[],
        needs_human_review=True,
        llm_call_ids=call_ids,
        error_message=error_message,
    )


def _format_error(exc: Exception) -> str:
    """Short, analyst-readable error for surfacing into the UI."""
    name = type(exc).__name__
    msg = str(exc)
    if not msg:
        return f"LLM verifier unavailable: {name}"
    # Cap to keep audit/UI display tidy; full text is in the llm_calls row.
    if len(msg) > 200:
        msg = msg[:197] + "..."
    return f"LLM verifier unavailable ({name}): {msg}"


def _try_parse(text: str) -> LLMSpanList | None:
    """Best-effort JSON extraction from a model response."""
    if not text:
        return None
    candidates: list[str] = []
    text = text.strip()

    if text.startswith("{"):
        candidates.append(text)
    fence = _JSON_FENCE_RE.search(text)
    if fence:
        candidates.append(fence.group(1))

    for candidate in candidates:
        try:
            data = json.loads(candidate)
            return LLMSpanList.model_validate(data)
        except (json.JSONDecodeError, ValidationError):
            continue
    return None


def _spans_from_llm(redacted_text: str, parsed: LLMSpanList) -> list[Span]:
    """Locate each LLM-reported substring in the redacted text and convert to Spans."""
    spans: list[Span] = []
    seen: set[tuple[int, int]] = set()
    for item in parsed.spans:
        needle = (item.text or "").strip()
        if not needle:
            continue
        start = redacted_text.find(needle)
        if start < 0:
            continue
        end = start + len(needle)
        if (start, end) in seen:
            continue
        seen.add((start, end))
        spans.append(
            Span(
                start=start,
                end=end,
                entity_type=item.type or "OTHER",
                score=0.9,
                text=needle,
            )
        )
    return spans
