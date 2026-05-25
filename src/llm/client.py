"""Single gateway for every Anthropic call.

Per design.md §3.3 / §5.12 / CLAUDE.md: every LLM call goes through this module
so the audit log captures prompt id+version, model, hashes, latency, and tokens
without scattered ad-hoc bookkeeping.

The full input/output text is persisted under {STORAGE_DIR}/llm/{hash}.txt
keyed by SHA-256; the database stores hashes only (per design.md §7).

Tests should pass a fake `client_factory` to inject a stub Anthropic client —
this avoids burning API quota in CI while keeping the audit-logging path under
test.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from anthropic import Anthropic

from audit.log import record_event
from config import get_settings
from db.models import LLMCall, LLMCallStatus
from db.session import SessionLocal


@dataclass(slots=True, frozen=True)
class LLMResult:
    text: str
    model: str
    prompt_id: str
    prompt_version: str
    input_hash: str
    output_hash: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    llm_call_id: str


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _llm_blob_dir() -> Path:
    base = get_settings().storage_dir / "llm"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _persist_blob(text: str) -> str:
    digest = _hash_text(text)
    target = _llm_blob_dir() / f"{digest}.txt"
    if not target.exists():
        target.write_text(text)
    return digest


def _serialize_messages(messages: list[dict[str, Any]], system: str | None) -> str:
    """Stable serialization for hashing — independent of dict key order."""
    payload = {"system": system or "", "messages": messages}
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


def _build_default_client() -> Anthropic:
    settings = get_settings()
    return Anthropic(api_key=settings.anthropic_api_key)


def call(
    *,
    prompt_id: str,
    prompt_version: str,
    model: str,
    system: str,
    messages: list[dict[str, Any]],
    submission_id: str | None = None,
    sections_referenced: list[str] | None = None,
    max_tokens: int = 1024,
    client_factory: Callable[[], Anthropic] | None = None,
) -> LLMResult:
    """Single entry point for Anthropic message calls.

    Persists full input/output text to STORAGE_DIR/llm/{hash}.txt and writes a
    row to llm_calls (hashes + tokens + latency + status).
    """
    factory = client_factory or _build_default_client
    client = factory()

    input_blob = _serialize_messages(messages, system)
    input_hash = _persist_blob(input_blob)

    started = time.perf_counter()
    api_error: Exception | None = None
    response_text = ""
    output_hash: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    status = LLMCallStatus.OK

    try:
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        if system:
            kwargs["system"] = system
        response = client.messages.create(**kwargs)

        parts: list[str] = []
        for block in getattr(response, "content", []) or []:
            text_part = getattr(block, "text", None)
            if text_part:
                parts.append(text_part)
        response_text = "".join(parts)
        output_hash = _persist_blob(response_text)

        usage = getattr(response, "usage", None)
        if usage is not None:
            input_tokens = getattr(usage, "input_tokens", None)
            output_tokens = getattr(usage, "output_tokens", None)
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
            input_hash=input_hash,
            output_hash=output_hash,
            sections_referenced=sections_referenced,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            status=status,
            error_message=str(api_error)[:1000] if api_error else None,
        )
        session.add(row)
        session.flush()
        record_event(
            event_type="llm.call",
            submission_id=submission_id,
            payload={
                "prompt_id": prompt_id,
                "prompt_version": prompt_version,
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
    prompt_id: str,
    prompt_version: str,
    model: str,
    system: str,
    user_text: str,
    image_png: bytes,
    submission_id: str | None = None,
    max_tokens: int = 2048,
    client_factory: Callable[[], Anthropic] | None = None,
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
        prompt_id=prompt_id,
        prompt_version=prompt_version,
        model=model,
        system=system,
        messages=messages,
        submission_id=submission_id,
        max_tokens=max_tokens,
        client_factory=client_factory,
    )
