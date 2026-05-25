"""client.call() — provider dispatch, audit-log shape, error handling.

The audit-log contract (one llm_calls row + one audit_events row per call)
must hold across all four providers. We stub the Provider so no SDK ever
runs.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from db.models import AuditEvent, LLMCall, LLMCallStatus
from db.session import SessionLocal
from llm.client import call
from llm.providers.base import ProviderName, ProviderResult


class _StubProvider:
    def __init__(
        self, *, text: str = "hello", input_tokens: int = 5, output_tokens: int = 2
    ) -> None:
        self._text = text
        self._in = input_tokens
        self._out = output_tokens
        self.last_kwargs: dict[str, Any] | None = None

    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult:
        self.last_kwargs = {
            "system": system,
            "messages": messages,
            "model": model,
            "max_tokens": max_tokens,
        }
        return ProviderResult(
            text=self._text, input_tokens=self._in, output_tokens=self._out
        )


def _factory(stub: _StubProvider) -> Any:
    def _fn(_name: ProviderName) -> _StubProvider:
        return stub

    return _fn


@pytest.mark.parametrize(
    "provider",
    [
        "anthropic_direct",
        "anthropic_bedrock",
        "anthropic_vertex",
        "openai_direct",
        "azure_openai",
    ],
)
def test_call_persists_provider_to_llm_calls_and_audit_events(provider):
    stub = _StubProvider(text="ok", input_tokens=11, output_tokens=3)
    result = call(
        provider=provider,
        prompt_id="phi_verification",
        prompt_version="v1",
        model="some-model",
        system="be terse",
        messages=[{"role": "user", "content": "hi"}],
        provider_factory=_factory(stub),
    )

    assert result.provider == provider
    assert result.text == "ok"
    assert result.input_tokens == 11
    assert result.output_tokens == 3

    with SessionLocal() as s:
        row = s.scalars(select(LLMCall).where(LLMCall.id == result.llm_call_id)).one()
        assert row.provider == provider
        assert row.model == "some-model"
        assert row.input_tokens == 11
        assert row.output_tokens == 3
        assert row.status == LLMCallStatus.OK

        events = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "llm.call")
        ).all()
        assert any(e.payload and e.payload.get("provider") == provider for e in events)


def test_call_passes_through_to_adapter_send():
    stub = _StubProvider()
    call(
        provider="openai_direct",
        prompt_id="phi_verification",
        prompt_version="v1",
        model="gpt-4o-mini",
        system="sys",
        messages=[{"role": "user", "content": "q"}],
        max_tokens=99,
        provider_factory=_factory(stub),
    )
    assert stub.last_kwargs == {
        "system": "sys",
        "messages": [{"role": "user", "content": "q"}],
        "model": "gpt-4o-mini",
        "max_tokens": 99,
    }


def test_call_records_api_error_and_reraises():
    class _BoomProvider:
        def send(self, **_: Any) -> ProviderResult:
            raise RuntimeError("upstream went bang")

    with pytest.raises(RuntimeError, match="upstream went bang"):
        call(
            provider="anthropic_direct",
            prompt_id="phi_verification",
            prompt_version="v1",
            model="claude-x",
            system="",
            messages=[{"role": "user", "content": "hi"}],
            provider_factory=lambda _name: _BoomProvider(),
        )

    with SessionLocal() as s:
        row = s.scalars(
            select(LLMCall).order_by(LLMCall.timestamp.desc()).limit(1)
        ).one()
        assert row.status == LLMCallStatus.API_ERROR
        assert row.provider == "anthropic_direct"
        assert "upstream went bang" in (row.error_message or "")


def test_default_factory_constructs_real_adapters_when_creds_present(monkeypatch):
    """Smoke test that _default_provider_factory wires the right adapter class
    for each provider name. Adapters are constructed but SDK clients are
    monkeypatched so nothing hits the wire."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-y")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "sk-z")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://h.openai.azure.com/")
    monkeypatch.setenv("GCP_PROJECT_ID", "p")
    monkeypatch.setenv("GCP_REGION", "us-east5")

    class _FakeClient:
        def __init__(self, **_: Any) -> None:
            pass

    import llm.providers.anthropic_p as ap
    import llm.providers.openai_p as op

    monkeypatch.setattr(ap, "Anthropic", _FakeClient)
    monkeypatch.setattr(ap, "AnthropicBedrock", _FakeClient)
    monkeypatch.setattr(ap, "AnthropicVertex", _FakeClient)
    monkeypatch.setattr(op, "OpenAI", _FakeClient)
    monkeypatch.setattr(op, "AzureOpenAI", _FakeClient)

    from llm.client import _default_provider_factory
    from llm.providers import AnthropicProvider, OpenAIProvider

    assert isinstance(_default_provider_factory("anthropic_direct"), AnthropicProvider)
    assert isinstance(_default_provider_factory("anthropic_bedrock"), AnthropicProvider)
    assert isinstance(_default_provider_factory("anthropic_vertex"), AnthropicProvider)
    assert isinstance(_default_provider_factory("openai_direct"), OpenAIProvider)
    assert isinstance(_default_provider_factory("azure_openai"), OpenAIProvider)
