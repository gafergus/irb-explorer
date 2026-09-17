"""Single gateway for every LLM call.

Per design.md §3.3 / §5.12 / CLAUDE.md: every LLM call goes through this module
so the audit log captures provider, prompt id+version, model, hashes, latency,
and tokens without scattered ad-hoc bookkeeping.

Caller picks the provider per call (anthropic_direct / anthropic_bedrock /
anthropic_vertex / openai_direct / azure_openai) and a provider-native model
string. The provider adapters in src/llm/providers/ handle SDK differences;
this module owns the audit-log path.

The full input/output text is persisted under {STORAGE_DIR}/llm/{hash}.txt
keyed by SHA-256; the database stores hashes only (per design.md §7).

Tests should pass a `provider_factory` callable to inject stub Provider
instances — this avoids burning API quota in CI while keeping the audit-logging
path under test.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from audit.log import record_event
from db.models import CacheStatus, LLMCall, LLMCallStatus
from db.session import SessionLocal
from ingest.storage import read_llm_blob, write_llm_blob

from .providers import (
    AnthropicProvider,
    OpenAIProvider,
    Provider,
    ProviderName,
)

log = logging.getLogger(__name__)


@dataclass(slots=True, frozen=True)
class CallContext:
    """What went into the prompt besides the pinned regulation sections.

    ``sections_referenced`` on :func:`call` covers the pinned corpus, which is
    keyed and deterministic. Everything here is the *variable* context — the
    institution knowledge base, calibration examples, the house-voice block, and
    any analyst steer on a re-run — and it lands one-column-per-fact on
    ``llm_calls`` so a reviewer can prove what the model saw.

    Invariant this exists to protect: ``prompt_version`` identifies the
    **template**. Per-call variable content (submission text, regulation text,
    and everything here) is identified by ``input_hash`` plus these columns. A
    steer must therefore never change ``prompt_version``, and must never be
    placed in the ``system`` prompt — ``system`` is what ``prompt_version``
    names.
    """

    kb_chunks_referenced: list[dict[str, Any]] | None = None
    #: Why the knowledge base returned what it did -- a
    #: `kb.retrieve.RetrievalOutcome`. Recorded beside the chunks because an
    #: empty list is ambiguous on its own: "found nothing relevant" and "could
    #: not run at all" are different facts and only one needs fixing.
    kb_retrieval_outcome: str | None = None
    steer_hash: str | None = None
    steer_round: int | None = None
    example_set_version: str | None = None
    example_set_hash: str | None = None
    house_style_version: str | None = None


@dataclass(slots=True, frozen=True)
class LLMResult:
    text: str
    model: str
    provider: ProviderName
    prompt_id: str
    prompt_version: str
    input_hash: str
    output_hash: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    llm_call_id: str


def _serialize_messages(messages: list[dict[str, Any]], system: str | None) -> str:
    """Stable serialization for hashing — independent of dict key order."""
    payload = {"system": system or "", "messages": messages}
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


def _default_provider_factory(name: ProviderName) -> Provider:
    match name:
        case "anthropic_direct":
            return AnthropicProvider(variant="direct")
        case "anthropic_bedrock":
            return AnthropicProvider(variant="bedrock")
        case "anthropic_vertex":
            return AnthropicProvider(variant="vertex")
        case "openai_direct":
            return OpenAIProvider(variant="direct")
        case "azure_openai":
            return OpenAIProvider(variant="azure")


#: How much more room a cut-off answer is given on the retry. Generous on
#: purpose: the point is to finish the answer, not to creep up on it one
#: increment at a time while paying for each attempt.
_TRUNCATION_ESCALATION = 4

#: The most any single call may be escalated to. A model that truncates at
#: every budget is a different problem, and retrying it forever is not a fix.
_ESCALATION_CEILING = 32_000



#: One lock per in-flight prompt. Two identical calls arriving together both
#: miss the recorded-answer lookup -- neither has been written yet -- so both
#: reach the provider, which is free to answer the SAME input two different
#: ways at temperature 0 (found on the built bundle 2026-09-16: one answer
#: contained "Wait, let me reconsider"). Both then land under one key and a
#: later caller replays whichever wrote last. That is the determinism
#: guarantee failing exactly when it matters, since a batch of uploads is how
#: identical text arrives. The second caller now waits for the first to
#: record, then replays it: one provider call, identical answers.
#:
#: In-process, which is the whole story while stages run as BackgroundTasks
#: in one uvicorn. When the pipeline moves to Arq workers (R8) this becomes
#: a claim on the database instead, the way `run_progress.begin()` is.
_IN_FLIGHT: dict[str, threading.Lock] = {}
_IN_FLIGHT_GUARD = threading.Lock()


def _lock_for(input_hash: str) -> threading.Lock:
    with _IN_FLIGHT_GUARD:
        lock = _IN_FLIGHT.get(input_hash)
        if lock is None:
            lock = _IN_FLIGHT[input_hash] = threading.Lock()
        return lock


def _recorded_answer(
    session: Any, *, input_hash: str, provider: str, model: str
) -> LLMCall | None:
    """The most recent successful call with this exact prompt, or None.

    `input_hash` is the SHA-256 of the *entire* rendered prompt -- system plus
    every message, which is the submission text, the pinned regulation text,
    the knowledge-base chunks, the house-style block and any analyst steer. So
    the key needs no invalidation logic: change the document, the prompt
    version, the corpus, the KB or the model and the hash differs by
    construction, and the call re-runs. Nothing here can go stale.

    Rows whose blob has been purged by retention are skipped -- the hash is
    still recorded but the answer is gone, and a review must not be served
    from a file that no longer exists.
    """
    return (
        session.query(LLMCall)
        .filter(
            LLMCall.input_hash == input_hash,
            LLMCall.provider == provider,
            LLMCall.model == model,
            LLMCall.status == LLMCallStatus.OK,
            LLMCall.output_hash.isnot(None),
            LLMCall.retention_purged_at.is_(None),
        )
        .order_by(LLMCall.timestamp.desc(), LLMCall.id.desc())
        .first()
    )


def _read_recorded_output(row: LLMCall) -> str | None:
    """The stored text of a recorded answer, or None if it cannot be read.

    Never raises. A missing or unreadable blob means the cache cannot answer,
    which is a reason to ask the model -- not a reason to fail a review.
    """
    try:
        return read_llm_blob(row.output_hash or "")
    except Exception:  # noqa: BLE001 -- any failure means "no recorded answer"
        log.warning(
            "llm_calls row %s claims output %s but the blob could not be read; "
            "re-running the call",
            row.id,
            row.output_hash,
        )
        return None



def call(
    *,
    provider: ProviderName,
    prompt_id: str,
    prompt_version: str,
    model: str,
    system: str,
    messages: list[dict[str, Any]],
    submission_id: str | None = None,
    sections_referenced: list[str] | None = None,
    context: CallContext | None = None,
    max_tokens: int = 1024,
    bypass_cache: bool = False,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> LLMResult:
    """Single entry point for LLM message calls.

    Persists full input/output text to STORAGE_DIR/llm/{hash}.txt and writes a
    row to llm_calls (provider + hashes + tokens + latency + status).

    ``context`` records the non-pinned prompt content (KB chunks, calibration
    examples, house style, analyst steer) — see :class:`CallContext`.
    """
    ctx = context or CallContext()
    factory = provider_factory or _default_provider_factory
    adapter = factory(provider)

    input_blob = _serialize_messages(messages, system)
    input_hash = write_llm_blob(input_blob)

    # Everything from lookup to record runs under the prompt's lock, so an
    # identical caller arriving mid-flight waits and replays rather than
    # asking again. See `_IN_FLIGHT`.
    with _lock_for(input_hash):
        started = time.perf_counter()
        api_error: Exception | None = None
        response_text = ""
        output_hash: str | None = None
        input_tokens: int | None = None
        output_tokens: int | None = None
        status = LLMCallStatus.OK

        # Has this exact prompt been answered before? Read the recorded answer
        # whether or not it will be served: on a bypass it is what the fresh
        # answer gets compared against.
        cache_status = CacheStatus.MISS
        escalated = False
        source_call_id: str | None = None
        previous_output_hash: str | None = None
        recorded_text: str | None = None
        with SessionLocal() as session:
            recorded = _recorded_answer(
                session, input_hash=input_hash, provider=provider, model=model
            )
            if recorded is not None:
                candidate_text = _read_recorded_output(recorded)
                if candidate_text is not None:
                    # Point at the call that actually ASKED the model, not at
                    # whichever replay happened to be most recent. A `hit` never
                    # paid for its answer, so its own source is the origin; a
                    # `miss` or a `bypass` made a real request and is one. Without
                    # this the column is hop-by-hop -- run 3 pointing at run 2's
                    # replay -- and answering "which call produced this answer?"
                    # means walking a chain of arbitrary length.
                    source_call_id = (
                        recorded.cache_source_call_id
                        if recorded.cache_status == CacheStatus.HIT
                        else recorded.id
                    )
                    previous_output_hash = recorded.output_hash
                    recorded_text = candidate_text
                    cache_status = (
                        CacheStatus.BYPASS if bypass_cache else CacheStatus.HIT
                    )

        if cache_status is CacheStatus.HIT:
            # No provider request, no tokens, no cost. Token columns stay NULL
            # rather than zero: a reader totalling spend must be able to tell
            # "nothing was spent" from "we did not record it".
            response_text = recorded_text or ""
            output_hash = previous_output_hash
        else:
            try:
                result = adapter.send(
                    system=system,
                    messages=messages,
                    model=model,
                    max_tokens=max_tokens,
                )
                # A cut-off answer is not a badly-written one, and the two used to
                # be indistinguishable: truncated text is not valid JSON, so every
                # caller's malformed-output path handled it by re-rendering a
                # STRICTER prompt -- which adds no room. More budget is the remedy
                # that matches the diagnosis.
                if result.truncated:
                    roomier = min(max_tokens * _TRUNCATION_ESCALATION, _ESCALATION_CEILING)
                    if roomier > max_tokens:
                        log.warning(
                            "%s was cut off at %s output tokens; asking again with "
                            "%s. Consider raising the budget at the call site.",
                            prompt_id,
                            max_tokens,
                            roomier,
                        )
                        result = adapter.send(
                            system=system,
                            messages=messages,
                            model=model,
                            max_tokens=roomier,
                        )
                        escalated = True
                response_text = result.text
                output_hash = write_llm_blob(response_text)
                input_tokens = result.input_tokens
                output_tokens = result.output_tokens
            except Exception as exc:
                api_error = exc
                status = LLMCallStatus.API_ERROR

        latency_ms = int((time.perf_counter() - started) * 1000)

        with SessionLocal() as session:
            row = LLMCall(
                submission_id=submission_id,
                prompt_id=prompt_id,
                prompt_version=prompt_version,
                model=model,
                provider=provider,
                input_hash=input_hash,
                output_hash=output_hash,
                sections_referenced=sections_referenced,
                latency_ms=latency_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                status=status,
                error_message=str(api_error)[:1000] if api_error else None,
                kb_chunks_referenced=ctx.kb_chunks_referenced,
                kb_retrieval_outcome=ctx.kb_retrieval_outcome,
                steer_hash=ctx.steer_hash,
                steer_round=ctx.steer_round,
                example_set_version=ctx.example_set_version,
                example_set_hash=ctx.example_set_hash,
                house_style_version=ctx.house_style_version,
                cache_status=cache_status,
                cache_source_call_id=source_call_id,
                max_tokens_escalated=escalated,
            )
            session.add(row)
            session.flush()
            record_event(
                event_type="llm.call",
                submission_id=submission_id,
                payload={
                    "prompt_id": prompt_id,
                    "prompt_version": prompt_version,
                    "provider": provider,
                    "model": model,
                    "status": status,
                    "latency_ms": latency_ms,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "llm_call_id": row.id,
                    "cache_status": cache_status,
                    "kb_retrieval_outcome": ctx.kb_retrieval_outcome,
                    "max_tokens_escalated": escalated,
                },
                session=session,
            )
            if cache_status is CacheStatus.BYPASS:
                # A person deliberately overrode a recorded answer. That is the
                # only thing in this product that can change what a given text
                # reviews to, so it is news whether or not the answer moved --
                # "we re-asked and got the same thing" is the more reassuring
                # result and it must be equally visible.
                record_event(
                    event_type="llm.cache_bypassed",
                    submission_id=submission_id,
                    payload={
                        "prompt_id": prompt_id,
                        "prompt_version": prompt_version,
                        "provider": provider,
                        "model": model,
                        "input_hash": input_hash,
                        "superseded_call_id": source_call_id,
                        "superseded_output_hash": previous_output_hash,
                        "llm_call_id": row.id,
                        "output_hash": output_hash,
                        "answer_changed": output_hash != previous_output_hash,
                        "status": status,
                    },
                    session=session,
                )
            session.commit()
            llm_call_id = row.id

        if api_error is not None:
            raise api_error

        return LLMResult(
            text=response_text,
            model=model,
            provider=provider,
            prompt_id=prompt_id,
            prompt_version=prompt_version,
            input_hash=input_hash,
            output_hash=output_hash or "",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            llm_call_id=llm_call_id,
        )


def call_vision(
    *,
    provider: ProviderName = "anthropic_direct",
    prompt_id: str,
    prompt_version: str,
    model: str,
    system: str,
    user_text: str,
    image_png: bytes,
    submission_id: str | None = None,
    max_tokens: int = 2048,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> LLMResult:
    """Vision-augmented LLM call. Audits identically to call(); the image
    bytes are included in the input hash via base64 in the serialized blob."""
    import base64

    image_b64 = base64.b64encode(image_png).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": image_b64,
                    },
                },
                {"type": "text", "text": user_text},
            ],
        }
    ]
    return call(
        provider=provider,
        prompt_id=prompt_id,
        prompt_version=prompt_version,
        model=model,
        system=system,
        messages=messages,
        submission_id=submission_id,
        max_tokens=max_tokens,
        provider_factory=provider_factory,
    )
