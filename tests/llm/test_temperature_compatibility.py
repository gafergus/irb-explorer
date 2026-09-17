"""Sending `temperature` must not make a model uncallable.

Commit c422c35 set `temperature=0` on every call, to remove the randomness we
control. It went out unconditionally, and `temperature` is **deprecated** on
the current model generation -- `claude-opus-5`, `claude-sonnet-5` and
`claude-opus-4-8` all answer 400. `claude-opus-4-8` is this repo's shipped
default for BOTH `review_model` and `triage_model`, so a default install could
not run a single review check or triage a single submission.

Nothing caught it. Every test stubs the provider, so no test exercises the real
adapter against a real API, and every measurement run happened to pin
`claude-sonnet-4-5-20250929`, which still accepts the parameter.

The repair is deliberately self-healing rather than a list of model names. A
hardcoded list is what just rotted: the set of models that accept this
parameter is the provider's to change, and it changed without us. So the
adapter asks, remembers the answer for the process, and never asks that model
again.
"""

from __future__ import annotations

from typing import Any

import pytest

from llm.providers import anthropic_p
from llm.providers.anthropic_p import AnthropicProvider


class _FakeMessages:
    """Rejects `temperature` the way the current generation does."""

    def __init__(self, *, rejects_temperature: bool) -> None:
        self.rejects = rejects_temperature
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.rejects and "extra_body" in kwargs:
            raise RuntimeError(
                "Error code: 400 - {'type': 'error', 'error': {'type': "
                "'invalid_request_error', 'message': '`temperature` is "
                "deprecated for this model'}}"
            )

        class _Resp:
            content = [type("B", (), {"text": "ok"})()]
            usage = type("U", (), {"input_tokens": 1, "output_tokens": 1})()

        return _Resp()


def _provider(*, rejects: bool) -> tuple[AnthropicProvider, _FakeMessages]:
    messages = _FakeMessages(rejects_temperature=rejects)
    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider._client = type("C", (), {"messages": messages})()
    return provider, messages


@pytest.fixture(autouse=True)
def _forget_what_we_learned() -> None:
    """The memo is process-wide by design; tests must not inherit it."""
    anthropic_p.forget_temperature_support()


def test_a_model_that_accepts_temperature_is_sent_it() -> None:
    """Greedy decoding stays the default wherever it can be asked for."""
    provider, messages = _provider(rejects=False)
    provider.send(system="s", messages=[], model="claude-haiku-4-5", max_tokens=8)
    assert messages.calls[0]["extra_body"] == {"temperature": 0}


def test_a_model_that_rejects_temperature_is_still_callable() -> None:
    """The regression. A 400 on a deprecated parameter must not take the
    product down -- it means this model decides its own sampling."""
    provider, messages = _provider(rejects=True)
    result = provider.send(system="s", messages=[], model="claude-opus-5", max_tokens=8)
    assert result.text == "ok"
    assert "extra_body" in messages.calls[0]
    assert "extra_body" not in messages.calls[1]


def test_the_answer_is_remembered_so_the_cost_is_paid_once() -> None:
    """One wasted round trip per model per process, not per call. Nine review
    checks must not each discover this separately."""
    provider, messages = _provider(rejects=True)
    for _ in range(3):
        provider.send(system="s", messages=[], model="claude-opus-5", max_tokens=8)
    assert len(messages.calls) == 4, [list(c) for c in messages.calls]
    assert all("extra_body" not in c for c in messages.calls[1:])


def test_what_is_learned_is_per_model_not_global() -> None:
    """One model refusing must not silently drop greedy decoding everywhere."""
    provider, messages = _provider(rejects=True)
    provider.send(system="s", messages=[], model="claude-opus-5", max_tokens=8)

    ok_provider, ok_messages = _provider(rejects=False)
    ok_provider.send(system="s", messages=[], model="claude-haiku-4-5", max_tokens=8)
    assert ok_messages.calls[0]["extra_body"] == {"temperature": 0}


def test_an_unrelated_bad_request_is_not_swallowed() -> None:
    """Only a refusal that names `temperature` is retried. Anything else is a
    real error and must surface, not be retried into a confusing second
    failure."""
    messages = _FakeMessages(rejects_temperature=False)

    def _explode(**_kw: Any) -> Any:
        raise RuntimeError("Error code: 400 - model not found")

    messages.create = _explode  # type: ignore[method-assign]
    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider._client = type("C", (), {"messages": messages})()

    with pytest.raises(RuntimeError, match="model not found"):
        provider.send(system="s", messages=[], model="nope", max_tokens=8)


def test_the_check_budget_leaves_room_for_a_real_finding() -> None:
    """A truncated answer is a parse failure that costs a retry, and twice
    costs the check entirely.

    Measured 2026-09-12: at 1500 tokens, truncation accounted for 8 of 9
    strict retries across three models, and one check on a two-consent-form
    study failed twice -- no row, review incomplete, determination gate shut.
    A finding carries a verbatim excerpt plus reasoning, and the current
    generation of models spends output budget before emitting text at all.
    """
    from review.runner import _CHECK_MAX_TOKENS

    assert _CHECK_MAX_TOKENS >= 4000, (
        "too tight for a finding that quotes its evidence; this silently "
        "truncated real reviews"
    )


def test_the_adapter_sends_nothing_the_installed_sdk_rejects() -> None:
    """Every keyword the adapter passes to `messages.create()` must be one the
    INSTALLED SDK accepts. Structural, no network.

    2026-09-16: the lockfile resolved anthropic 1.6.0, which dropped
    `temperature` from `create()` at 1.0.0. The adapter still passed it as a
    keyword, so every call raised a client-side TypeError before any request
    was made -- and the self-heal, which watches for an HTTP 400, never saw
    it. The frozen bundle booted, passed its smoke test, and could not review
    a single document. Every test stubs the provider; this one asks the real
    SDK what it will take.
    """
    import inspect

    from anthropic.resources.messages import Messages

    accepted = set(inspect.signature(Messages.create).parameters)
    sent = {"model", "max_tokens", "messages", "system", "extra_body"}
    unknown = sent - accepted
    assert not unknown, f"adapter passes keywords the SDK rejects: {unknown}"


def test_temperature_travels_in_extra_body_not_as_a_keyword() -> None:
    """The keyword form is exactly what broke; pin the shape."""
    provider, messages = _provider(rejects=False)
    provider.send(system="s", messages=[], model="claude-haiku-4-5", max_tokens=8)
    call = messages.calls[0]
    assert "temperature" not in call
    assert call.get("extra_body") == {"temperature": 0}
