"""LLM verification tests use a stub `call_fn` injected into `verify_with_llm`
so CI never hits the real Anthropic API. This keeps the audit-logging path
under test without burning quota."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from db.models import LLMCall
from db.session import SessionLocal
from deidentify.llm_verification import verify_with_llm
from deidentify.presidio_pass import DeidResult, Span
from llm.client import LLMResult


def _stub_call_factory(
    *,
    response_text: str,
    response_text_2: str | None = None,
) -> Callable[..., LLMResult]:
    """Returns a callable shaped like llm.client.call that records each
    invocation in a real llm_calls row (for audit-path coverage) and returns a
    canned response on the first call, optionally a different one on retry."""
    invocations: list[dict[str, Any]] = []

    def stub(**kwargs: Any) -> LLMResult:
        from ingest.storage import write_llm_blob as _persist_blob
        from llm.client import _serialize_messages

        invocations.append(kwargs)
        body = response_text if len(invocations) == 1 else (
            response_text_2 if response_text_2 is not None else response_text
        )
        with SessionLocal() as session:
            row = LLMCall(
                submission_id=kwargs.get("submission_id"),
                prompt_id=kwargs["prompt_id"],
                prompt_version=kwargs["prompt_version"],
                model=kwargs["model"],
                input_hash=_persist_blob(_serialize_messages(kwargs["messages"], kwargs.get("system"))),
                output_hash=_persist_blob(body),
                latency_ms=1,
                input_tokens=10,
                output_tokens=5,
                status="ok",
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            call_id = row.id

        return LLMResult(
            text=body,
            model=kwargs["model"],
            provider=kwargs["provider"],
            prompt_id=kwargs["prompt_id"],
            prompt_version=kwargs["prompt_version"],
            input_hash="dummy",
            output_hash="dummy",
            input_tokens=10,
            output_tokens=5,
            latency_ms=1,
            llm_call_id=call_id,
        )

    stub.invocations = invocations  # type: ignore[attr-defined]
    return stub


@pytest.fixture
def presidio_with_residue() -> DeidResult:
    """A Presidio output that contains an obvious identifier the LLM should catch."""
    redacted = (
        "Subject visited <REDACTED:LOCATION> on <REDACTED:DATE_TIME>. "
        "Coordinator Akira Tanaka noted nothing unusual."
    )
    return DeidResult(redacted_text=redacted, spans=[
        Span(start=20, end=39, entity_type="LOCATION", score=0.9),
        Span(start=43, end=66, entity_type="DATE_TIME", score=0.9),
    ])


def test_llm_finds_residual_identifier_first_try(presidio_with_residue: DeidResult) -> None:
    canned = json.dumps({
        "spans": [
            {"text": "Akira Tanaka", "type": "PERSON", "reason": "person name"},
        ]
    })
    stub = _stub_call_factory(response_text=canned)

    result = verify_with_llm(presidio_with_residue, call_fn=stub)

    assert not result.needs_human_review
    assert len(result.llm_added_spans) == 1
    assert result.llm_added_spans[0].text == "Akira Tanaka"
    assert "<REDACTED:PERSON>" in result.redacted_text
    assert "Akira Tanaka" not in result.redacted_text
    assert len(stub.invocations) == 1  # type: ignore[attr-defined]
    assert len(result.llm_call_ids) == 1


def test_llm_retry_then_succeed(presidio_with_residue: DeidResult) -> None:
    bad_first = "I cannot output JSON, please send a different prompt."
    good_second = json.dumps({"spans": [{"text": "Akira Tanaka", "type": "PERSON"}]})
    stub = _stub_call_factory(response_text=bad_first, response_text_2=good_second)

    result = verify_with_llm(presidio_with_residue, call_fn=stub)

    assert not result.needs_human_review
    assert result.llm_added_spans[0].text == "Akira Tanaka"
    assert len(stub.invocations) == 2  # type: ignore[attr-defined]
    # Strict suffix should be present on the retry's user prompt.
    retry_user = stub.invocations[1]["messages"][0]["content"]  # type: ignore[attr-defined]
    assert "CRITICAL" in retry_user


def test_llm_two_failures_marks_needs_human_review(
    presidio_with_residue: DeidResult,
) -> None:
    bad = "still not JSON"
    stub = _stub_call_factory(response_text=bad)

    result = verify_with_llm(presidio_with_residue, call_fn=stub)

    assert result.needs_human_review is True
    assert result.llm_added_spans == []
    assert len(stub.invocations) == 2  # type: ignore[attr-defined]
    assert len(result.llm_call_ids) == 2


def test_disabling_llm_verification_is_a_passthrough(
    presidio_with_residue: DeidResult, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Per design.md §10 Q4 — when phi_llm_verification_enabled is False the
    verifier short-circuits and Presidio output is canonical."""
    from config import Settings

    def fake_settings() -> Settings:
        s = Settings()
        s.phi_llm_verification_enabled = False
        return s

    monkeypatch.setattr("deidentify.llm_verification.get_settings", fake_settings)

    result = verify_with_llm(presidio_with_residue)

    assert not result.needs_human_review
    assert result.llm_added_spans == []
    assert result.redacted_text == presidio_with_residue.redacted_text
    assert result.llm_call_ids == []


def test_handles_json_in_code_fence(presidio_with_residue: DeidResult) -> None:
    fenced = """```json
{"spans": [{"text": "Akira Tanaka", "type": "PERSON"}]}
```"""
    stub = _stub_call_factory(response_text=fenced)
    result = verify_with_llm(presidio_with_residue, call_fn=stub)
    assert not result.needs_human_review
    assert len(result.llm_added_spans) == 1


def test_api_error_falls_back_to_presidio_only(
    presidio_with_residue: DeidResult,
) -> None:
    """A 401 (or any other API error) from the LLM must NOT fail the whole
    de-id task. Presidio output is preserved, the document is flagged
    needs_human_review, and an analyst-readable error_message is recorded."""
    invocations: list[dict[str, Any]] = []

    class FakeAuthError(Exception):
        pass

    def failing_runner(**kwargs: Any) -> LLMResult:
        invocations.append(kwargs)
        raise FakeAuthError("Error code: 401 - invalid x-api-key")

    result = verify_with_llm(presidio_with_residue, call_fn=failing_runner)

    # Fallback fired: Presidio output is canonical, no LLM-added spans, but
    # needs_human_review is True so the analyst sees the document.
    assert result.needs_human_review is True
    assert result.llm_added_spans == []
    assert result.redacted_text == presidio_with_residue.redacted_text
    assert result.presidio_spans == presidio_with_residue.spans

    # Error message is populated and analyst-readable (not a raw stack trace).
    assert result.error_message is not None
    assert "FakeAuthError" in result.error_message
    assert "401" in result.error_message

    # We did NOT retry on an API error — the strict-prompt retry exists for
    # malformed JSON, not for transport failures.
    assert len(invocations) == 1


def test_malformed_then_api_error(presidio_with_residue: DeidResult) -> None:
    """First attempt returns malformed JSON, retry attempt raises API error.
    The verifier should fall back to Presidio-only and record the API error."""
    bad_json = "definitely not json"
    invocations: list[dict[str, Any]] = []

    def runner(**kwargs: Any) -> LLMResult:
        from ingest.storage import write_llm_blob as _persist_blob
        from llm.client import _serialize_messages

        invocations.append(kwargs)
        if len(invocations) == 1:
            with SessionLocal() as session:
                row = LLMCall(
                    submission_id=kwargs.get("submission_id"),
                    prompt_id=kwargs["prompt_id"],
                    prompt_version=kwargs["prompt_version"],
                    model=kwargs["model"],
                    input_hash=_persist_blob(
                        _serialize_messages(kwargs["messages"], kwargs.get("system"))
                    ),
                    output_hash=_persist_blob(bad_json),
                    latency_ms=1,
                    status="ok",
                )
                session.add(row)
                session.commit()
                session.refresh(row)
                call_id = row.id
            return LLMResult(
                text=bad_json,
                model=kwargs["model"],
                provider=kwargs["provider"],
                prompt_id=kwargs["prompt_id"],
                prompt_version=kwargs["prompt_version"],
                input_hash="x",
                output_hash="x",
                input_tokens=1,
                output_tokens=1,
                latency_ms=1,
                llm_call_id=call_id,
            )
        raise RuntimeError("upstream timeout")

    result = verify_with_llm(presidio_with_residue, call_fn=runner)

    assert result.needs_human_review is True
    assert result.llm_added_spans == []
    assert result.error_message is not None
    assert "RuntimeError" in result.error_message
    # Two attempts happened: first malformed, second raised.
    assert len(invocations) == 2
    # First call was tracked before it returned malformed; second raised
    # before tracking, so exactly one llm_call_id surfaces.
    assert len(result.llm_call_ids) == 1
