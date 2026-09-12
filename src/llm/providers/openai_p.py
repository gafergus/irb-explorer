"""OpenAI adapter — covers openai_direct and azure_openai.

Both variants use the same `client.chat.completions.create(...)` shape. The
SDK's OpenAI and AzureOpenAI classes differ only in construction.

Two normalizations vs Anthropic:
- system is prepended as a {"role": "system"} message, not a top-level kwarg
- prompt_tokens / completion_tokens map to input_tokens / output_tokens
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from openai import AzureOpenAI, OpenAI

from config import get_settings

from .anthropic_p import (
    _TEMPERATURE_REFUSED,
    _is_temperature_refusal,
)
from .base import ProviderResult

log = logging.getLogger(__name__)


class OpenAIProvider:
    def __init__(self, *, variant: Literal["direct", "azure"]) -> None:
        s = get_settings()
        if variant == "direct":
            if not s.openai_api_key:
                raise RuntimeError("OPENAI_API_KEY not set")
            self._client: Any = OpenAI(api_key=s.openai_api_key)
        else:
            missing = [
                name
                for name in ("azure_openai_api_key", "azure_openai_endpoint")
                if not getattr(s, name)
            ]
            if missing:
                raise RuntimeError(f"Azure OpenAI not configured: {missing}")
            self._client = AzureOpenAI(
                api_key=s.azure_openai_api_key,
                azure_endpoint=s.azure_openai_endpoint,
                api_version=s.azure_openai_api_version,
            )

    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult:
        full_messages: list[dict[str, Any]] = (
            [{"role": "system", "content": system}, *messages] if system else list(messages)
        )

        # Greedy decoding wherever it can be asked for -- see the note in
        # `anthropic_p.py`. The same trap exists here: OpenAI's reasoning
        # models reject `temperature` outright, so sending it unconditionally
        # would make them uncallable. Learned per model, never hardcoded.
        kwargs: dict[str, Any] = {
            "model": model,  # Azure: deployment name; OpenAI direct: model id
            "messages": full_messages,
            "max_tokens": max_tokens,
        }
        if model not in _TEMPERATURE_REFUSED:
            kwargs["temperature"] = 0

        try:
            resp = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            if not (kwargs.get("temperature") is not None
                    and _is_temperature_refusal(exc)):
                raise
            log.info(
                "%s refuses `temperature`; retrying without it and remembering. "
                "Determinism for this model rests on the gateway cache alone.",
                model,
            )
            _TEMPERATURE_REFUSED.add(model)
            kwargs.pop("temperature", None)
            resp = self._client.chat.completions.create(**kwargs)

        choice = resp.choices[0]
        text = getattr(choice.message, "content", None) or ""
        usage = getattr(resp, "usage", None)
        return ProviderResult(
            text=text,
            input_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
            output_tokens=getattr(usage, "completion_tokens", None) if usage else None,
            # OpenAI's name for the same fact Anthropic calls "max_tokens".
            truncated=getattr(choice, "finish_reason", None) == "length",
        )
