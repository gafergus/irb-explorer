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
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from audit.log import record_event
from db.models import LLMCall, LLMCallStatus
from db.session import SessionLocal
from ingest.storage import write_llm_blob

from .providers import (
    AnthropicProvider,
    OpenAIProvider,
    Provider,
    ProviderName,
)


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

    started = time.perf_counter()
    api_error: Exception | None = None
    response_text = ""
    output_hash: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    status = LLMCallStatus.OK

    try:
        result = adapter.send(
            system=system,
            messages=messages,
            model=model,
            max_tokens=max_tokens,
        )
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
            steer_hash=ctx.steer_hash,
            steer_round=ctx.steer_round,
            example_set_version=ctx.example_set_version,
            example_set_hash=ctx.example_set_hash,
            house_style_version=ctx.house_style_version,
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
