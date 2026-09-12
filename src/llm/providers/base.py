"""Provider Protocol — normalized adapter contract for the LLM gateway.

Each provider adapter wraps one vendor SDK and returns a vendor-agnostic
ProviderResult. The gateway in src/llm/client.py owns the audit log and only
ever sees ProviderResult, never SDK-specific response shapes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

ProviderName = Literal[
    "anthropic_direct",
    "anthropic_bedrock",
    "anthropic_vertex",
    "openai_direct",
    "azure_openai",
]


@dataclass(frozen=True, slots=True)
class ProviderResult:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    #: The model ran out of output budget mid-answer rather than finishing.
    #:
    #: Invisible until 2026-09-12, and its absence was expensive: a truncated
    #: answer is not valid JSON, so it took the *malformed output* path and was
    #: answered with a stricter prompt -- a remedy that adds no tokens. Eight of
    #: nine strict retries in a three-model comparison were this, and one check
    #: failed twice and left a review incomplete. Two different failures need
    #: telling apart before either can be handled.
    truncated: bool = False


class Provider(Protocol):
    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult: ...
