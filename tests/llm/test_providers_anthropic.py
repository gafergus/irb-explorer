"""AnthropicProvider — direct + bedrock + vertex variants.

We monkeypatch the SDK client classes at the import site so the test never
constructs real Anthropic / AnthropicBedrock / AnthropicVertex objects (they'd
try to talk to the wire on first call). The provider's job is to map our
normalized call into the SDK's `.messages.create(...)` shape and to map the
response back to ProviderResult.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest


@dataclass
class _FakeBlock:
    text: str


@dataclass
class _FakeUsage:
    input_tokens: int
    output_tokens: int


@dataclass
class _FakeResponse:
    content: list[_FakeBlock]
    usage: _FakeUsage


class _FakeMessages:
    def __init__(self, response: _FakeResponse) -> None:
        self._response = response
        self.captured: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> _FakeResponse:
        self.captured = kwargs
        return self._response


class _FakeAnthropic:
    """Stands in for Anthropic, AnthropicBedrock, and AnthropicVertex."""

    instances: list["_FakeAnthropic"] = []

    def __init__(self, **kwargs: Any) -> None:
        self.init_kwargs = kwargs
        self.messages = _FakeMessages(
            _FakeResponse(
                content=[_FakeBlock(text="hello"), _FakeBlock(text=" world")],
                usage=_FakeUsage(input_tokens=11, output_tokens=2),
            )
        )
        _FakeAnthropic.instances.append(self)


@pytest.fixture(autouse=True)
def _patch_sdks(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeAnthropic.instances.clear()
    import llm.providers.anthropic_p as ap

    monkeypatch.setattr(ap, "Anthropic", _FakeAnthropic)
    monkeypatch.setattr(ap, "AnthropicBedrock", _FakeAnthropic)
    monkeypatch.setattr(ap, "AnthropicVertex", _FakeAnthropic)


def test_direct_constructs_with_api_key_and_sends_messages(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-123")
    from llm.providers.anthropic_p import AnthropicProvider

    provider = AnthropicProvider(variant="direct")
    result = provider.send(
        system="be terse",
        messages=[{"role": "user", "content": "hi"}],
        model="claude-sonnet-4-6",
        max_tokens=64,
    )

    assert _FakeAnthropic.instances[0].init_kwargs == {"api_key": "sk-test-123"}
    captured = _FakeAnthropic.instances[0].messages.captured
    assert captured["model"] == "claude-sonnet-4-6"
    assert captured["max_tokens"] == 64
    assert captured["system"] == "be terse"
    assert captured["messages"] == [{"role": "user", "content": "hi"}]
    assert result.text == "hello world"
    assert result.input_tokens == 11
    assert result.output_tokens == 2


def test_direct_raises_when_api_key_missing(monkeypatch):
    # Pydantic Settings reads .env in addition to process env, so delenv
    # alone wouldn't unset it — empty string in process env wins and is
    # treated as "not configured" by the adapter.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    from llm.providers.anthropic_p import AnthropicProvider

    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider(variant="direct")


def test_direct_omits_system_kwarg_when_empty(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    from llm.providers.anthropic_p import AnthropicProvider

    provider = AnthropicProvider(variant="direct")
    provider.send(
        system="",
        messages=[{"role": "user", "content": "hi"}],
        model="claude-sonnet-4-6",
        max_tokens=16,
    )
    captured = _FakeAnthropic.instances[0].messages.captured
    assert "system" not in captured, "empty system should not be sent — matches existing behavior"


def test_bedrock_constructs_with_aws_region(monkeypatch):
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    from llm.providers.anthropic_p import AnthropicProvider

    provider = AnthropicProvider(variant="bedrock")
    result = provider.send(
        system="",
        messages=[{"role": "user", "content": "hi"}],
        model="anthropic.claude-sonnet-4-20250514-v1:0",
        max_tokens=16,
    )

    assert _FakeAnthropic.instances[0].init_kwargs == {"aws_region": "us-east-1"}
    assert result.text == "hello world"
    assert result.input_tokens == 11


def test_bedrock_passes_none_region_when_unset(monkeypatch):
    """boto3's standard credential chain picks up the region — don't second-guess it."""
    monkeypatch.delenv("AWS_REGION", raising=False)
    from llm.providers.anthropic_p import AnthropicProvider

    AnthropicProvider(variant="bedrock")
    assert _FakeAnthropic.instances[0].init_kwargs == {"aws_region": None}


def test_vertex_constructs_with_project_and_region(monkeypatch):
    monkeypatch.setenv("GCP_PROJECT_ID", "my-irb-project")
    monkeypatch.setenv("GCP_REGION", "us-east5")
    from llm.providers.anthropic_p import AnthropicProvider

    provider = AnthropicProvider(variant="vertex")
    result = provider.send(
        system="be terse",
        messages=[{"role": "user", "content": "hi"}],
        model="claude-opus-4-6@20251022",
        max_tokens=64,
    )

    init = _FakeAnthropic.instances[0].init_kwargs
    assert init == {"project_id": "my-irb-project", "region": "us-east5"}
    captured = _FakeAnthropic.instances[0].messages.captured
    assert captured["model"] == "claude-opus-4-6@20251022"
    assert captured["system"] == "be terse"
    assert result.text == "hello world"
    assert result.input_tokens == 11
    assert result.output_tokens == 2


def test_vertex_raises_when_project_missing(monkeypatch):
    monkeypatch.setenv("GCP_PROJECT_ID", "")
    monkeypatch.setenv("GCP_REGION", "us-east5")
    from llm.providers.anthropic_p import AnthropicProvider

    with pytest.raises(RuntimeError, match="Vertex AI not configured"):
        AnthropicProvider(variant="vertex")


def test_vertex_raises_when_region_missing(monkeypatch):
    monkeypatch.setenv("GCP_PROJECT_ID", "my-irb-project")
    monkeypatch.setenv("GCP_REGION", "")
    from llm.providers.anthropic_p import AnthropicProvider

    with pytest.raises(RuntimeError, match="Vertex AI not configured"):
        AnthropicProvider(variant="vertex")


def test_response_with_no_usage_returns_none_tokens(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    from llm.providers.anthropic_p import AnthropicProvider

    provider = AnthropicProvider(variant="direct")
    provider._client.messages._response = _FakeResponse(
        content=[_FakeBlock(text="ok")],
        usage=None,  # type: ignore[arg-type]
    )
    result = provider.send(
        system="",
        messages=[{"role": "user", "content": "hi"}],
        model="claude-sonnet-4-6",
        max_tokens=8,
    )
    assert result.text == "ok"
    assert result.input_tokens is None
    assert result.output_tokens is None
