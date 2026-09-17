"""Anthropic adapter — covers anthropic_direct, anthropic_bedrock, anthropic_vertex.

All three variants share `client.messages.create(...)` and the same response
shape (`response.content[].text`, `response.usage.input_tokens/output_tokens`);
only the client construction differs.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from anthropic import Anthropic, AnthropicBedrock, AnthropicVertex

from config import get_settings

from .base import ProviderResult

log = logging.getLogger(__name__)

#: Models observed to refuse `temperature`, learned at runtime and remembered
#: for the life of the process.
#:
#: Deliberately NOT a hardcoded list of model names. A list is exactly what
#: rotted here: `temperature` was sent unconditionally from c422c35, and the
#: current generation deprecated it -- `claude-opus-5`, `claude-sonnet-5` and
#: `claude-opus-4-8` all answer 400. The last of those is this repo's shipped
#: default for both `review_model` and `triage_model`, so a default install
#: could not run a single review check. Which models accept this parameter is
#: the provider's to change, and it will change again; asking is the only
#: answer that stays correct.
_TEMPERATURE_REFUSED: set[str] = set()


def forget_temperature_support() -> None:
    """Clear what has been learned. For tests; the memo is process-wide."""
    _TEMPERATURE_REFUSED.clear()


def _is_temperature_refusal(exc: Exception) -> bool:
    """Whether this failure is the provider rejecting `temperature` itself.

    Matched on the message rather than an exception class so the adapter does
    not depend on which SDK error type a given version raises. Narrow on
    purpose: any other 400 is a real error and must surface unchanged, not be
    retried into a second, more confusing failure.
    """
    text = str(exc)
    return "temperature" in text and ("400" in text or "invalid_request" in text)


class AnthropicProvider:
    def __init__(self, *, variant: Literal["direct", "bedrock", "vertex"]) -> None:
        s = get_settings()
        match variant:
            case "direct":
                if not s.anthropic_api_key:
                    raise RuntimeError("ANTHROPIC_API_KEY not set")
                self._client: Any = Anthropic(api_key=s.anthropic_api_key)
            case "bedrock":
                # boto3's standard credential chain handles auth; region falls
                # through to AWS_REGION / AWS_DEFAULT_REGION when unset.
                self._client = AnthropicBedrock(aws_region=s.aws_region)
            case "vertex":
                missing = [
                    name
                    for name in ("gcp_project_id", "gcp_region")
                    if not getattr(s, name)
                ]
                if missing:
                    raise RuntimeError(f"Vertex AI not configured: {missing}")
                # Application Default Credentials handle auth; pass project +
                # region only.
                self._client = AnthropicVertex(
                    project_id=s.gcp_project_id,
                    region=s.gcp_region,
                )

    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult:
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        if system:
            kwargs["system"] = system

        # Greedy decoding wherever it can be asked for. This product's whole
        # claim is that the same submission reviewed twice says the same
        # thing, and the sampling default is the most variable setting there
        # is, chosen by nobody.
        #
        # It is necessary and NOT sufficient: hosted inference is not
        # bit-identical run to run (float reduction order varies with batch
        # shape) and the Messages API exposes no seed. The gateway's cache is
        # what makes determinism a property; this makes a cache miss land
        # close to the answer already recorded. On a model that refuses the
        # parameter, determinism rests on the cache ALONE -- which is worth
        # knowing when reading a bypassed re-run on such a model.
        # Through `extra_body`, never as a keyword. The SDK removed
        # `temperature` from `messages.create()` at 1.0.0 -- the lockfile
        # resolved 1.6.0 on 2026-09-16 and every call died on a client-side
        # TypeError that never reached the API, so the 400-based self-heal
        # below never saw it. `extra_body` merges into the request body on
        # every SDK version this product has shipped with, and the provider
        # answers exactly as it did before: 200 on a model that accepts the
        # parameter, 400 on one that has deprecated it.
        if model not in _TEMPERATURE_REFUSED:
            kwargs["extra_body"] = {"temperature": 0}

        try:
            resp = self._client.messages.create(**kwargs)
        except Exception as exc:
            if not (kwargs.get("extra_body") is not None
                    and _is_temperature_refusal(exc)):
                raise
            # One wasted round trip per model per process, never per call --
            # nine review checks must not each discover this separately.
            log.info(
                "%s refuses `temperature`; retrying without it and remembering. "
                "Determinism for this model rests on the gateway cache alone.",
                model,
            )
            _TEMPERATURE_REFUSED.add(model)
            kwargs.pop("extra_body", None)
            resp = self._client.messages.create(**kwargs)

        parts: list[str] = []
        for block in getattr(resp, "content", []) or []:
            text_part = getattr(block, "text", None)
            if text_part:
                parts.append(text_part)
        usage = getattr(resp, "usage", None)
        return ProviderResult(
            text="".join(parts),
            input_tokens=getattr(usage, "input_tokens", None) if usage else None,
            output_tokens=getattr(usage, "output_tokens", None) if usage else None,
            truncated=getattr(resp, "stop_reason", None) == "max_tokens",
        )
