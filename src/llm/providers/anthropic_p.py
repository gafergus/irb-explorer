"""Anthropic adapter — covers anthropic_direct, anthropic_bedrock, anthropic_vertex.

All three variants share `client.messages.create(...)` and the same response
shape (`response.content[].text`, `response.usage.input_tokens/output_tokens`);
only the client construction differs.
"""

from __future__ import annotations

from typing import Any, Literal

from anthropic import Anthropic, AnthropicBedrock, AnthropicVertex

from config import get_settings

from .base import ProviderResult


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
        )
