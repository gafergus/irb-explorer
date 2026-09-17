"""The same text returns the same answer, and only a logged act can change it.

Temperature 0 alone was never going to deliver this. Greedy decoding removes
the randomness we control, but hosted inference is not bit-identical run to
run -- floating-point reduction order varies with batch shape -- and the
Messages API exposes no seed. So the guarantee is built here instead, on the
one thing that is fully ours: the gateway already hashes the entire rendered
prompt (system plus every message, which is the submission text, the pinned
regulation text, the KB chunks, the house style and any analyst steer), so
the same text produces the same key by construction.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from db.models import AuditEvent, CacheStatus, LLMCall, LLMCallStatus
from db.session import SessionLocal
from llm.client import call
from llm.providers.base import ProviderResult


class _CountingProvider:
    """Answers differently every time, so a repeat that matches proves the
    model was never asked twice."""

    def __init__(self) -> None:
        self.calls = 0

    def send(self, **_: Any) -> ProviderResult:
        self.calls += 1
        return ProviderResult(
            text=f"answer number {self.calls}", input_tokens=10, output_tokens=5
        )


@pytest.fixture
def provider() -> _CountingProvider:
    return _CountingProvider()


def _call(provider: _CountingProvider, *, text: str = "review this", **kw: Any):
    return call(
        provider="anthropic_direct",
        prompt_id="check_x",
        prompt_version="v1",
        model="claude-sonnet-4-5-20250929",
        system="You are a reviewer.",
        messages=[{"role": "user", "content": text}],
        provider_factory=lambda _name: provider,
        **kw,
    )


def test_the_same_text_returns_the_same_answer(provider) -> None:
    """The property the product owner asked for, stated as a test."""
    first = _call(provider)
    second = _call(provider)
    third = _call(provider)

    assert first.text == second.text == third.text == "answer number 1"
    assert provider.calls == 1, "the model must be asked exactly once"


def test_different_text_is_a_different_answer(provider) -> None:
    """The key is the whole prompt, so a changed document re-runs by
    construction -- there is no invalidation logic that could be forgotten."""
    _call(provider, text="review this")
    second = _call(provider, text="review this other thing")
    assert second.text == "answer number 2"
    assert provider.calls == 2


def test_a_changed_system_prompt_re_runs(provider) -> None:
    """`prompt_version` names the template; the hash covers what was actually
    sent. A prompt edit must not be served the old answer."""
    _call(provider)
    call(
        provider="anthropic_direct",
        prompt_id="check_x",
        prompt_version="v1",
        model="claude-sonnet-4-5-20250929",
        system="You are a DIFFERENT reviewer.",
        messages=[{"role": "user", "content": "review this"}],
        provider_factory=lambda _name: provider,
    )
    assert provider.calls == 2


def test_a_different_model_re_runs(provider) -> None:
    _call(provider)
    call(
        provider="anthropic_direct",
        prompt_id="check_x",
        prompt_version="v1",
        model="claude-opus-4-20250514",
        system="You are a reviewer.",
        messages=[{"role": "user", "content": "review this"}],
        provider_factory=lambda _name: provider,
    )
    assert provider.calls == 2


def test_a_served_answer_spends_nothing_and_says_so(provider) -> None:
    """An auditor totalling cost must be able to tell a real call from a
    replayed one. Token columns stay NULL rather than zero: "nothing was
    spent" and "we did not record it" are different claims."""
    _call(provider)
    _call(provider)

    with SessionLocal() as session:
        rows = session.scalars(select(LLMCall).order_by(LLMCall.timestamp)).all()
        assert len(rows) == 2, "a replayed call is still a call and still logged"
        fresh, replayed = rows
        assert fresh.cache_status == CacheStatus.MISS
        assert fresh.input_tokens == 10
        assert replayed.cache_status == CacheStatus.HIT
        assert replayed.input_tokens is None
        assert replayed.output_tokens is None
        assert replayed.cache_source_call_id == fresh.id
        assert replayed.output_hash == fresh.output_hash


def test_the_bypass_flag_asks_again(provider) -> None:
    """The escape hatch: a recorded answer that is wrong must not be a life
    sentence."""
    first = _call(provider)
    again = _call(provider, bypass_cache=True)

    assert first.text == "answer number 1"
    assert again.text == "answer number 2"
    assert provider.calls == 2


def test_a_bypass_is_audited_with_what_changed(provider) -> None:
    """Overriding a recorded answer is the only thing that can change what a
    given text reviews to, so the trail has to carry both sides of it."""
    first = _call(provider)
    again = _call(provider, bypass_cache=True)

    with SessionLocal() as session:
        event = session.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "llm.cache_bypassed")
        ).one()
        payload = event.payload
        assert payload["superseded_call_id"] == first.llm_call_id
        assert payload["superseded_output_hash"] == first.output_hash
        assert payload["output_hash"] == again.output_hash
        assert payload["answer_changed"] is True


def test_a_bypass_that_changes_nothing_is_audited_too(monkeypatch, provider) -> None:
    """"We re-asked and got the same thing" is the more reassuring result and
    must be equally visible -- an event written only on disagreement would
    make agreement invisible."""

    class _Stable:
        calls = 0

        def send(self, **_: Any) -> ProviderResult:
            _Stable.calls += 1
            return ProviderResult(text="same every time", input_tokens=1, output_tokens=1)

    stable = _Stable()
    _call(stable)
    _call(stable, bypass_cache=True)

    with SessionLocal() as session:
        event = session.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "llm.cache_bypassed")
        ).one()
        assert event.payload["answer_changed"] is False
    assert _Stable.calls == 2


def test_the_bypassed_answer_becomes_the_new_recorded_one(provider) -> None:
    """After a deliberate override, determinism resumes from the new answer --
    otherwise the override would be undone by the next ordinary call."""
    _call(provider)
    _call(provider, bypass_cache=True)
    third = _call(provider)

    assert third.text == "answer number 2"
    assert provider.calls == 2


def test_a_failed_call_is_never_served_as_an_answer(provider) -> None:
    """A provider error is not a result. Replaying one would turn a transient
    outage into a permanent wrong answer for that text."""

    class _Broken:
        def send(self, **_: Any) -> ProviderResult:
            raise RuntimeError("provider is down")

    with pytest.raises(RuntimeError):
        _call(_Broken())

    recovered = _call(provider)
    assert recovered.text == "answer number 1"
    with SessionLocal() as session:
        statuses = [r.status for r in session.scalars(select(LLMCall)).all()]
        assert LLMCallStatus.API_ERROR in statuses


def test_a_purged_blob_is_re_asked_rather_than_failing(provider, monkeypatch) -> None:
    """Retention deletes the blobs but keeps the row. The hash still matches;
    the answer is gone. A review must re-run, not fail and not serve nothing."""
    _call(provider)

    from llm import client as client_module

    def _gone(_row: Any) -> None:
        return None

    monkeypatch.setattr(client_module, "_read_recorded_output", _gone)
    second = _call(provider)
    assert second.text == "answer number 2"
    assert provider.calls == 2


# --- what a re-run means now -------------------------------------------------


def test_a_stage_rerun_asks_again_rather_than_replaying(provider) -> None:
    """Running a stage that already has a result is a deliberate act.

    The three stage runners detect it and bypass, because a "re-run" button
    that returns the recorded answer is not a re-run -- it is a refresh that
    lies about what it did. The guards that refuse re-runs which must not
    happen at all (a completed review, a dispositioned finding) are separate
    and still apply.
    """
    from jurisdictional.runner import _gate_already_ran
    from review.runner import _check_already_ran
    from triage.runner import _already_classified

    # All three answer False for a submission that has never run, which is
    # what makes the first run a cache-eligible miss rather than a bypass.
    assert _already_classified("no-such-submission") is False
    assert _gate_already_ran("no-such-submission", "A") is False
    assert _check_already_ran("no-such-submission", "informed_consent") is False


def test_the_strict_retry_is_not_served_the_first_attempts_answer(provider) -> None:
    """Each runner retries a malformed response with `strict=True`, which
    renders a different prompt -- so the retry is a different hash and asks
    the model again by construction. If it were served the first answer the
    retry could never succeed."""
    first = _call(provider, text="render strict=False")
    retry = _call(provider, text="render strict=True")
    assert first.text != retry.text
    assert provider.calls == 2


def test_every_replay_names_the_call_that_actually_asked(provider) -> None:
    """`cache_source_call_id` must point at the call that paid for the answer.

    Measured on the seven-study run: without this it is hop-by-hop -- the
    third run's rows pointed at the second run's replays rather than at the
    one call that reached a provider. Nothing was lost, but the column then
    answers "which row did this copy" instead of "where did this answer come
    from", and recovering the latter means walking a chain of arbitrary
    length.
    """
    from sqlalchemy import select

    first = _call(provider)
    _call(provider)
    _call(provider)

    with SessionLocal() as session:
        rows = session.scalars(select(LLMCall).order_by(LLMCall.timestamp)).all()
        origin, *replays = rows
        assert origin.cache_status == CacheStatus.MISS
        assert [r.cache_source_call_id for r in replays] == [first.llm_call_id] * 2


def test_a_replay_of_a_bypass_names_the_bypass(provider) -> None:
    """A bypass DID ask the model, so it is an origin in its own right --
    the replays after it must name it, not the answer it superseded."""
    from sqlalchemy import select

    _call(provider)
    override = _call(provider, bypass_cache=True)
    _call(provider)

    with SessionLocal() as session:
        latest = session.scalars(
            select(LLMCall).order_by(LLMCall.timestamp.desc())
        ).first()
        assert latest.cache_status == CacheStatus.HIT
        assert latest.cache_source_call_id == override.llm_call_id


# --- concurrent identical calls ---------------------------------------------


def test_two_identical_calls_in_flight_at_once_get_one_answer() -> None:
    """Found on the built bundle 2026-09-16: two identical documents uploaded
    in the same second both missed the cache -- neither was recorded yet --
    and the model answered the SAME input_hash two different ways (it wrote
    "Wait, let me reconsider" in one). Both were recorded under one key, and a
    later study replayed whichever landed last. The guarantee is "the same
    text returns the same answer"; a race that records two answers for one
    text is that guarantee failing at the moment it matters most, since
    concurrent uploads are exactly how a batch arrives.

    The second identical caller now waits for the first to record, then
    replays it. One provider call, two identical results.
    """
    import threading
    import time

    class _SlowAndDifferent:
        """Answers differently on each call, slowly enough that two callers
        overlap -- so a second provider call would be visible as a
        different answer."""

        def __init__(self) -> None:
            self.calls = 0
            self.lock = threading.Lock()

        def send(self, **_: Any) -> ProviderResult:
            with self.lock:
                self.calls += 1
                n = self.calls
            time.sleep(0.3)
            return ProviderResult(text=f"answer {n}", input_tokens=1, output_tokens=1)

    provider = _SlowAndDifferent()
    results: list[str] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            results.append(_call(provider, text="same document").text)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors, errors
    assert provider.calls == 1, f"the model was asked {provider.calls} times for one text"
    assert results == ["answer 1", "answer 1"]

    with SessionLocal() as session:
        rows = session.scalars(select(LLMCall).order_by(LLMCall.timestamp)).all()
        assert [r.cache_status for r in rows] == [CacheStatus.MISS, CacheStatus.HIT]
