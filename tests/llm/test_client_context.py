"""client.call(context=...) — per-call context provenance on llm_calls.

Guards the invariant that ``prompt_version`` identifies the *template* while
the variable prompt content (KB chunks, calibration examples, house style,
analyst steer) is identified by ``input_hash`` plus the named context columns.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from db.models import LLMCall
from db.session import SessionLocal
from llm.client import CallContext, call
from llm.providers.base import ProviderName, ProviderResult


class _StubProvider:
    def send(
        self, *, system: str, messages: list[dict[str, Any]], model: str, max_tokens: int
    ) -> ProviderResult:
        return ProviderResult(text="ok", input_tokens=1, output_tokens=1)


def _factory(_name: ProviderName) -> _StubProvider:
    return _StubProvider()


def _call(**kwargs: Any) -> Any:
    return call(
        provider="anthropic_direct",
        prompt_id="p",
        prompt_version="v1",
        model="m",
        system="sys",
        messages=[{"role": "user", "content": "hi"}],
        provider_factory=_factory,
        **kwargs,
    )


def _row(llm_call_id: str) -> LLMCall:
    with SessionLocal() as session:
        row = session.execute(
            select(LLMCall).where(LLMCall.id == llm_call_id)
        ).scalar_one()
        session.expunge(row)
        return row


def test_context_is_optional_and_defaults_to_null() -> None:
    """Pre-existing callers must keep working; NULL means 'did not exist'."""
    row = _row(_call().llm_call_id)
    assert row.kb_chunks_referenced is None
    assert row.steer_hash is None
    assert row.steer_round is None
    assert row.example_set_version is None
    assert row.example_set_hash is None
    assert row.house_style_version is None


def test_all_six_context_fields_persist() -> None:
    chunks = [{"chunk_id": "c1", "content_sha256": "a" * 64, "score": 0.83}]
    result = _call(
        context=CallContext(
            kb_chunks_referenced=chunks,
            steer_hash="b" * 64,
            steer_round=1,
            example_set_version="3",
            example_set_hash="c" * 64,
            house_style_version="v1+deadbeef",
        )
    )
    row = _row(result.llm_call_id)
    assert row.kb_chunks_referenced == chunks
    assert row.steer_hash == "b" * 64
    assert row.steer_round == 1
    assert row.example_set_version == "3"
    assert row.example_set_hash == "c" * 64
    assert row.house_style_version == "v1+deadbeef"


def test_partial_context_leaves_the_rest_null() -> None:
    row = _row(_call(context=CallContext(house_style_version="v1")).llm_call_id)
    assert row.house_style_version == "v1"
    assert row.steer_hash is None
    assert row.kb_chunks_referenced is None


def test_steer_round_zero_is_stored_not_coerced_to_null() -> None:
    """Round 0 is a real value (the original call), distinct from 'no steer'."""
    row = _row(_call(context=CallContext(steer_round=0)).llm_call_id)
    assert row.steer_round == 0


def test_context_does_not_change_prompt_version_or_input_hash_inputs() -> None:
    """Context columns are metadata about the call, not part of the template.

    Two calls with identical messages but different context must share an
    input_hash — the hash covers system+messages, and the steer/KB/example text
    reaches the model *through* those, not through these columns.
    """
    a = _call(context=CallContext(house_style_version="v1"))
    b = _call(context=CallContext(house_style_version="v2", steer_round=2))
    assert a.input_hash == b.input_hash
    assert a.prompt_version == b.prompt_version == "v1"
    assert _row(a.llm_call_id).house_style_version == "v1"
    assert _row(b.llm_call_id).house_style_version == "v2"


def test_call_context_is_frozen() -> None:
    """It is audit provenance; nothing should mutate it after the call."""
    ctx = CallContext(steer_round=1)
    try:
        ctx.steer_round = 2  # type: ignore[misc]
    except Exception as exc:
        assert exc.__class__.__name__ in {"FrozenInstanceError", "AttributeError"}
    else:  # pragma: no cover - would be a regression
        raise AssertionError("CallContext must be frozen")
