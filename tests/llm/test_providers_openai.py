"""OpenAIProvider — direct + azure variants.

Same SDK class for both (with different constructors). Tests cover:
- system string becomes a leading {"role": "system"} message
- prompt_tokens / completion_tokens map to input_tokens / output_tokens
- direct requires OPENAI_API_KEY; azure requires endpoint + api_key
- response.choices[0].message.content == "" path returns empty string
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest


@dataclass
class _FakeMessage:
    content: str | None


@dataclass
class _FakeChoice:
    message: _FakeMessage


@dataclass
class _FakeUsage:
    prompt_tokens: int
    completion_tokens: int


@dataclass
class _FakeResponse:
    choices: list[_FakeChoice]
    usage: _FakeUsage


class _FakeChatCompletions:
    def __init__(self, response: _FakeResponse) -> None:
        self._response = response
        self.captured: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> _FakeResponse:
        self.captured = kwargs
        return self._response


class _FakeOpenAIClient:
    instances: list["_FakeOpenAIClient"] = []

    def __init__(self, **kwargs: Any) -> None:
        self.init_kwargs = kwargs
        self.chat = type(
            "_Chat",
            (),
            {
                "completions": _FakeChatCompletions(
                    _FakeResponse(
                        choices=[_FakeChoice(message=_FakeMessage(content="hi there"))],
                        usage=_FakeUsage(prompt_tokens=17, completion_tokens=3),
                    )
                )
            },
        )()
        _FakeOpenAIClient.instances.append(self)


@pytest.fixture(autouse=True)
def _patch_sdks(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeOpenAIClient.instances.clear()
    import llm.providers.openai_p as op

    monkeypatch.setattr(op, "OpenAI", _FakeOpenAIClient)
    monkeypatch.setattr(op, "AzureOpenAI", _FakeOpenAIClient)


def test_direct_constructs_with_api_key_and_sends_messages(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-test")
    from llm.providers.openai_p import OpenAIProvider

    provider = OpenAIProvider(variant="direct")
    result = provider.send(
        system="be terse",
        messages=[{"role": "user", "content": "hi"}],
        model="gpt-4o-mini",
        max_tokens=64,
    )

    assert _FakeOpenAIClient.instances[0].init_kwargs == {"api_key": "sk-openai-test"}
    captured = _FakeOpenAIClient.instances[0].chat.completions.captured
    assert captured["model"] == "gpt-4o-mini"
    assert captured["max_tokens"] == 64
    # system must be prepended as a role=system message, not a top-level param
    assert captured["messages"][0] == {"role": "system", "content": "be terse"}
    assert captured["messages"][1] == {"role": "user", "content": "hi"}
    assert "system" not in captured

    assert result.text == "hi there"
    # OpenAI's prompt_tokens / completion_tokens map to our input/output
    assert result.input_tokens == 17
    assert result.output_tokens == 3


def test_direct_omits_system_message_when_empty(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    from llm.providers.openai_p import OpenAIProvider

    provider = OpenAIProvider(variant="direct")
    provider.send(
        system="",
        messages=[{"role": "user", "content": "hi"}],
        model="gpt-4o-mini",
        max_tokens=8,
    )
    captured = _FakeOpenAIClient.instances[0].chat.completions.captured
    assert captured["messages"] == [{"role": "user", "content": "hi"}]


def test_direct_raises_when_api_key_missing(monkeypatch):
    # See the anthropic test for why this is setenv("") not delenv().
    monkeypatch.setenv("OPENAI_API_KEY", "")
    from llm.providers.openai_p import OpenAIProvider

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        OpenAIProvider(variant="direct")


def test_azure_constructs_with_endpoint_api_key_and_version(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "az-test-key")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://my-hospital.openai.azure.com/")
    monkeypatch.setenv("AZURE_OPENAI_API_VERSION", "2024-10-21")
    from llm.providers.openai_p import OpenAIProvider

    provider = OpenAIProvider(variant="azure")
    provider.send(
        system="be terse",
        messages=[{"role": "user", "content": "hi"}],
        model="irb-gpt4o-deployment",  # Azure: this is the deployment name
        max_tokens=32,
    )

    init = _FakeOpenAIClient.instances[0].init_kwargs
    assert init["api_key"] == "az-test-key"
    assert init["azure_endpoint"] == "https://my-hospital.openai.azure.com/"
    assert init["api_version"] == "2024-10-21"

    captured = _FakeOpenAIClient.instances[0].chat.completions.captured
    assert captured["model"] == "irb-gpt4o-deployment"


def test_azure_raises_with_helpful_message_when_misconfigured(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "")
    from llm.providers.openai_p import OpenAIProvider

    with pytest.raises(RuntimeError, match="Azure OpenAI not configured"):
        OpenAIProvider(variant="azure")


def test_response_with_null_content_returns_empty_string(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    from llm.providers.openai_p import OpenAIProvider

    provider = OpenAIProvider(variant="direct")
    # OpenAI sometimes returns None for message.content (e.g. tool calls).
    provider._client.chat.completions._response = _FakeResponse(
        choices=[_FakeChoice(message=_FakeMessage(content=None))],
        usage=_FakeUsage(prompt_tokens=5, completion_tokens=0),
    )
    result = provider.send(
        system="",
        messages=[{"role": "user", "content": "hi"}],
        model="gpt-4o",
        max_tokens=8,
    )
    assert result.text == ""
    assert result.input_tokens == 5
