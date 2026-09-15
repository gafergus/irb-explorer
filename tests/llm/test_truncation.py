"""A cut-off answer is a different failure from a malformed one.

Both arrive as unparseable text, and until 2026-09-12 nothing told them apart.
So a truncated answer took the malformed-output path and was answered with a
*stricter prompt* -- a remedy that adds no output budget at all. Measured
across a three-model comparison: 8 of 9 strict retries were truncation, and on
one check (`informed_consent`, a study with two consent forms) the answer did
not fit twice, so no row was written, the review stayed incomplete and the
determination gate never opened.

Raising the budget alone would not have fixed it, because any budget can be
exceeded. What fixes it is noticing.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from db.models import LLMCall
from db.session import SessionLocal
from llm.client import call
from llm.providers.base import ProviderResult


class _TruncatesUntilGivenRoom:
    """Cut off below `needs` output tokens, complete at or above it."""

    def __init__(self, needs: int) -> None:
        self.needs = needs
        self.budgets: list[int] = []

    def send(self, *, max_tokens: int, **_: Any) -> ProviderResult:
        self.budgets.append(max_tokens)
        if max_tokens < self.needs:
            return ProviderResult(
                text='{"outcome": "pa', input_tokens=10, output_tokens=max_tokens,
                truncated=True,
            )
        return ProviderResult(
            text='{"outcome": "pass"}', input_tokens=10, output_tokens=20
        )


def _call(provider: Any, **kw: Any):
    return call(
        provider="anthropic_direct",
        prompt_id="check_x",
        prompt_version="v1",
        model="claude-sonnet-5",
        system="s",
        messages=[{"role": "user", "content": "review this"}],
        provider_factory=lambda _n: provider,
        **kw,
    )


def test_a_truncated_answer_is_retried_with_more_room() -> None:
    """The fix. More budget is the remedy that matches the diagnosis."""
    provider = _TruncatesUntilGivenRoom(needs=2000)
    result = _call(provider, max_tokens=1000)

    assert result.text == '{"outcome": "pass"}'
    assert provider.budgets[0] == 1000
    assert provider.budgets[1] > 1000, "the retry must actually add room"


def test_an_answer_that_fits_is_not_retried() -> None:
    """No escalation when nothing was cut off — this must not double the cost
    of every ordinary call."""
    provider = _TruncatesUntilGivenRoom(needs=100)
    _call(provider, max_tokens=1000)
    assert len(provider.budgets) == 1


def test_only_the_complete_answer_is_recorded() -> None:
    """The recorded-answer cache keys on the prompt, and `max_tokens` is not
    part of the prompt. So a truncated answer and a complete one share a key,
    and recording the truncated one would serve a broken review forever."""
    provider = _TruncatesUntilGivenRoom(needs=2000)
    _call(provider, max_tokens=1000)

    with SessionLocal() as session:
        rows = session.scalars(select(LLMCall)).all()
        assert len(rows) == 1, "the discarded attempt must not become an answer"
        assert rows[0].output_hash is not None

    # ...and the next identical call replays the complete answer, not the stub.
    again = _call(_TruncatesUntilGivenRoom(needs=2000), max_tokens=1000)
    assert again.text == '{"outcome": "pass"}'


def test_escalation_is_bounded() -> None:
    """A model that truncates at any budget must not be retried forever."""
    provider = _TruncatesUntilGivenRoom(needs=10**9)
    _call(provider, max_tokens=1000)
    assert len(provider.budgets) <= 2, provider.budgets


def test_the_trail_says_the_answer_had_to_be_retried_for_room() -> None:
    """An operator tuning budgets needs to see this happening, otherwise the
    only symptom is a slightly larger bill."""
    provider = _TruncatesUntilGivenRoom(needs=2000)
    _call(provider, max_tokens=1000)
    with SessionLocal() as session:
        row = session.scalars(select(LLMCall)).one()
        assert row.max_tokens_escalated is True


def test_no_call_site_is_left_on_a_budget_that_cannot_hold_an_answer() -> None:
    """Every output budget in the product, in one assertion.

    Raising the review check alone would have left triage and the
    jurisdictional gates on 1024 — the same failure, waiting. They all produce
    structured output carrying a verbatim quotation, and the gateway's
    escalation is a safety net rather than a substitute for a sane budget:
    escalating costs a whole extra call.
    """
    from feedback.gate_steer import _STEER_MAX_TOKENS as GATE_STEER
    from feedback.service import _STEER_MAX_TOKENS as FINDING_STEER
    from jurisdictional.runner import _GATE_MAX_TOKENS
    from kb.conflicts import _CONFLICT_MAX_TOKENS
    from review.runner import _CHECK_MAX_TOKENS
    from triage.runner import _TRIAGE_MAX_TOKENS

    budgets = {
        "review check": _CHECK_MAX_TOKENS,
        "triage": _TRIAGE_MAX_TOKENS,
        "jurisdictional gate": _GATE_MAX_TOKENS,
        "finding steer": FINDING_STEER,
        "gate steer": GATE_STEER,
        "kb conflict check": _CONFLICT_MAX_TOKENS,
    }
    too_tight = {k: v for k, v in budgets.items() if v < 4000}
    assert not too_tight, f"these will truncate a quoted answer: {too_tight}"
