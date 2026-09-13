"""Stage 3 triage runner — run_triage() end to end with stubbed providers
(no SDK ever runs; the audit-log path stays under test)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, get_args

import pytest
from llm_stub import _GARBAGE, _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from corpus.check_mapping import load_check_mapping
from db.models import (
    AuditEvent,
    DocumentKind,
    LLMCall,
    StageName,
    Submission,
    SubmissionStage,
    TriageClassification,
)
from db.session import SessionLocal
from llm.prompts import triage_classifier
from telemetry.catalog import load_catalog
from triage.document_requirements import REVIEW_TYPES
from triage.runner import (
    TRIAGE_CHECK_IDS,
    TRIAGE_SUGGESTION_ID,
    TriageRunnerError,
    run_triage,
)
from triage.schemas import TriageResultPayload

_VALID_PAYLOAD = json.dumps(
    {
        "review_type": "expedited_drug",
        "subpart_b": False,
        "subpart_c": False,
        "subpart_d": True,
        "evidence_excerpt": "Children aged 8-15 will receive the study drug.",
        "reasoning": "Minimal risk within a published expedited category; drug intervention; subjects under 18.",
        "confidence": "high",
    }
)

_FENCED_PAYLOAD = f"Here is my classification:\n```json\n{_VALID_PAYLOAD}\n```\n"


def _seq(responses: list[str] | None = None) -> _SeqProvider:
    """Convenience constructor — avoids repeating the default keyword."""
    return _SeqProvider(responses, default=_VALID_PAYLOAD)


def _expected_sections() -> list[str]:
    """Derive the expected sections_referenced list from the check mapping.

    Union over the 5 TRIAGE_CHECK_IDS in the order the runner builds them
    (insertion-ordered dedup, matching _load_regulation_block logic).
    """
    mapping = load_check_mapping()
    seen: list[str] = []
    for check_id in TRIAGE_CHECK_IDS:
        for citation in mapping[check_id].citations:
            if citation not in seen:
                seen.append(citation)
    return seen


def _seed_submission(
    docs: list[tuple[DocumentKind, str, str]] | None = None,
    *,
    triage_applicable: bool = True,
) -> str:
    """Thin wrapper around the shared seed_submission helper, mapping the
    triage_applicable kwarg onto applicable_stage."""
    return seed_submission(
        docs,
        applicable_stage=StageName.TRIAGE if triage_applicable else None,
    )


def _default_docs() -> list[tuple[DocumentKind, str, str]]:
    return [
        (DocumentKind.PROTOCOL, "protocol.pdf", "Children aged 8-15 will receive the study drug."),
        (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
    ]


def _classification(submission_id: str) -> TriageClassification | None:
    with SessionLocal() as s:
        row = s.scalars(
            select(TriageClassification).where(
                TriageClassification.submission_id == submission_id
            )
        ).one_or_none()
        if row is not None:
            s.expunge(row)
    return row


def _run_failed_events(submission_id: str) -> list[AuditEvent]:
    with SessionLocal() as s:
        return s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "triage.run_failed",
                AuditEvent.submission_id == submission_id,
            )
        ).all()


# ---------------------------------------------------------------------------
# Schema pin
# ---------------------------------------------------------------------------


def test_payload_review_types_match_review_types_constant():
    """The review_type Literal must never drift from REVIEW_TYPES."""
    literal_values = get_args(
        TriageResultPayload.model_fields["review_type"].annotation
    )
    assert set(literal_values) == set(REVIEW_TYPES)
    assert len(literal_values) == 7


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_happy_path_writes_row_audit_signal_and_stage():
    submission_id = _seed_submission(_default_docs())
    stub = _seq()
    run_triage(submission_id, provider_factory=make_factory(stub))

    row = _classification(submission_id)
    assert row is not None
    assert row.proposed_review_type == "expedited_drug"
    assert row.subpart_b is False
    assert row.subpart_c is False
    assert row.subpart_d is True
    assert row.evidence_excerpt == "Children aged 8-15 will receive the study drug."
    assert row.confidence == "high"
    assert row.llm_call_id is not None
    assert row.prompt_version == triage_classifier.PROMPT_VERSION
    assert row.analyst_action is None
    assert row.analyst_review_type is None

    # Document-kind headers + corpus-injected regulation in the prompt text.
    prompt = stub.calls[0]["messages"][0]["content"]
    assert "=== protocol ===" in prompt
    assert ".pdf" not in prompt  # a filename is PII and is never sent
    assert "45_CFR_46.104" in prompt
    assert "45_CFR_46.110" in prompt

    with SessionLocal() as s:
        proposed = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "triage.proposed")
        ).all()
        assert len(proposed) == 1
        payload = proposed[0].payload
        assert payload["review_type"] == "expedited_drug"
        assert payload["subpart_b"] is False
        assert payload["subpart_c"] is False
        assert payload["subpart_d"] is True
        assert payload["llm_call_id"] == row.llm_call_id

        surfaced = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "signal.suggestion_surfaced"
            )
        ).all()
        assert len(surfaced) == 1
        signal = surfaced[0].payload
        assert signal["suggestion_id"] == TRIAGE_SUGGESTION_ID
        assert signal["outcome_code"] == "expedited_drug"
        assert signal["llm_call_id"] == row.llm_call_id
        assert signal["suggestion_version"] == load_catalog().version

        stage = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == submission_id,
                SubmissionStage.stage_name == StageName.TRIAGE.value,
            )
        ).one()
        assert stage.entered_at is not None


def test_sections_referenced_covers_all_five_checks():
    submission_id = _seed_submission(_default_docs())
    run_triage(submission_id, provider_factory=make_factory(_seq()))

    assert len(TRIAGE_CHECK_IDS) == 5
    expected = _expected_sections()
    # Sanity-check: 5 checks should yield at least 5 distinct citations.
    assert len(expected) >= 5
    with SessionLocal() as s:
        call = s.scalars(
            select(LLMCall).where(LLMCall.submission_id == submission_id)
        ).one()
        assert call.prompt_id == "triage_classifier"
        assert call.prompt_version == triage_classifier.PROMPT_VERSION
        # Set equality — the runner guarantees insertion-order dedup but
        # the order is an implementation detail of check_to_section.yaml.
        assert set(call.sections_referenced) == set(expected)


def test_code_fenced_json_parses_without_retry():
    submission_id = _seed_submission(_default_docs())
    stub = _seq([_FENCED_PAYLOAD])
    run_triage(submission_id, provider_factory=make_factory(stub))

    assert len(stub.calls) == 1  # no strict retry
    row = _classification(submission_id)
    assert row is not None and row.proposed_review_type == "expedited_drug"


# ---------------------------------------------------------------------------
# Strict retry
# ---------------------------------------------------------------------------


def test_malformed_then_valid_on_strict_retry():
    submission_id = _seed_submission(_default_docs())
    stub = _seq([_GARBAGE, _VALID_PAYLOAD])
    run_triage(submission_id, provider_factory=make_factory(stub))

    assert len(stub.calls) == 2
    # The second rendered prompt the stub saw was the strict variant.
    assert "CRITICAL: your previous reply" in stub.calls[1]["messages"][0]["content"]

    with SessionLocal() as s:
        calls = s.scalars(
            select(LLMCall).where(LLMCall.submission_id == submission_id)
        ).all()
        assert len(calls) == 2  # both calls audit-logged

    row = _classification(submission_id)
    assert row is not None and row.proposed_review_type == "expedited_drug"


def test_malformed_twice_writes_no_row_and_raises():
    submission_id = _seed_submission(_default_docs())
    stub = _seq([_GARBAGE, _GARBAGE])
    with pytest.raises(TriageRunnerError, match="unparseable"):
        run_triage(submission_id, provider_factory=make_factory(stub))

    assert _classification(submission_id) is None  # NO row written

    events = _run_failed_events(submission_id)
    assert len(events) == 1
    assert events[0].payload["error"] == "model output unparseable after strict retry"
    assert events[0].payload["llm_call_id"] is not None

    with SessionLocal() as s:
        proposed = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "triage.proposed")
        ).all()
    assert proposed == []


# ---------------------------------------------------------------------------
# Pre-flight refusals
# ---------------------------------------------------------------------------


def test_stage_not_applicable_raises_and_records_run_failed():
    submission_id = _seed_submission(_default_docs(), triage_applicable=False)
    stub = _seq()
    with pytest.raises(TriageRunnerError, match="not 'applicable'"):
        run_triage(submission_id, provider_factory=make_factory(stub))

    assert stub.calls == []  # refused before any LLM call
    events = _run_failed_events(submission_id)
    assert len(events) == 1
    assert "error" in events[0].payload


def test_confirmed_triage_refuses_with_zero_llm_calls():
    submission_id = _seed_submission(_default_docs())
    with SessionLocal() as s:
        sub = s.get(Submission, submission_id)
        sub.triage_confirmed_at = datetime.utcnow()
        s.commit()

    stub = _seq()
    with pytest.raises(TriageRunnerError, match="immutable"):
        run_triage(submission_id, provider_factory=make_factory(stub))

    assert stub.calls == []
    with SessionLocal() as s:
        calls = s.scalars(
            select(LLMCall).where(LLMCall.submission_id == submission_id)
        ).all()
    assert calls == []
    assert len(_run_failed_events(submission_id)) == 1


def test_unknown_submission_raises():
    with pytest.raises(TriageRunnerError, match="not found"):
        run_triage(str(uuid.uuid4()), provider_factory=make_factory(_seq()))


def test_no_deidentified_documents_raises_and_records_run_failed():
    submission_id = _seed_submission(docs=[])
    with pytest.raises(TriageRunnerError):
        run_triage(submission_id, provider_factory=make_factory(_seq()))
    assert len(_run_failed_events(submission_id)) == 1


# ---------------------------------------------------------------------------
# Re-run semantics
# ---------------------------------------------------------------------------


def test_provider_exception_raises_triage_runner_error_and_records_run_failed():
    """Provider.send() raising RuntimeError → TriageRunnerError, exactly one
    triage.run_failed row, no TriageClassification row written."""
    submission_id = _seed_submission(_default_docs())

    class _BoomProvider:
        def send(self, *, system: str, messages: list[Any], model: str, max_tokens: int) -> Any:  # noqa: ARG002
            raise RuntimeError("network timeout")

    def _boom_factory(_name: Any) -> _BoomProvider:
        return _BoomProvider()

    with pytest.raises(TriageRunnerError, match="network timeout"):
        run_triage(submission_id, provider_factory=_boom_factory)

    assert _classification(submission_id) is None  # no row written

    events = _run_failed_events(submission_id)
    assert len(events) == 1  # exactly one run_failed row
    assert "network timeout" in events[0].payload["error"]


def test_rerun_replaces_unconfirmed_row_in_place():
    submission_id = _seed_submission(_default_docs())
    run_triage(submission_id, provider_factory=make_factory(_seq()))
    first = _classification(submission_id)
    assert first is not None

    second_payload = json.dumps(
        {
            "review_type": "convened_other",
            "subpart_b": True,
            "subpart_c": False,
            "subpart_d": False,
            "evidence_excerpt": "Pregnant participants will undergo the procedure.",
            "reasoning": "Greater than minimal risk; Subpart B population.",
            "confidence": "medium",
        }
    )
    run_triage(
        submission_id, provider_factory=make_factory(_seq([second_payload]))
    )

    with SessionLocal() as s:
        rows = s.scalars(
            select(TriageClassification).where(
                TriageClassification.submission_id == submission_id
            )
        ).all()
        assert len(rows) == 1  # unique constraint holds — replaced in place
        row = rows[0]
        assert row.id == first.id
        assert row.proposed_review_type == "convened_other"
        assert row.subpart_b is True
        assert row.subpart_d is False
        assert row.llm_call_id != first.llm_call_id


def test_rerun_with_analyst_decided_row_raises():
    """A decided-but-unconfirmed row must not be silently overwritten."""
    submission_id = _seed_submission(_default_docs())
    run_triage(submission_id, provider_factory=make_factory(_seq()))

    with SessionLocal() as s:
        row = s.scalars(
            select(TriageClassification).where(
                TriageClassification.submission_id == submission_id
            )
        ).one()
        row.analyst_review_type = "convened_drug"
        row.analyst_action = "modify"
        row.analyst_decided_at = datetime.utcnow()
        s.commit()

    with pytest.raises(TriageRunnerError, match="immutable"):
        run_triage(submission_id, provider_factory=make_factory(_seq()))


# ---------------------------------------------------------------------------
# Coverage adds (review items 7a and 7b)
# ---------------------------------------------------------------------------


def test_provider_raises_on_strict_retry_records_one_run_failed():
    """First call returns garbage; STRICT retry call raises → TriageRunnerError
    + exactly one triage.run_failed event (no double-record)."""
    submission_id = _seed_submission(_default_docs())

    call_count = 0

    class _GarbageThenBoom:
        def send(
            self,
            *,
            system: str,
            messages: list[Any],
            model: str,
            max_tokens: int,
        ) -> Any:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                from llm.providers.base import ProviderResult

                return ProviderResult(text=_GARBAGE, input_tokens=10, output_tokens=5)
            raise RuntimeError("provider crash on strict retry")

    def _gtb_factory(_name: Any) -> _GarbageThenBoom:
        return _GarbageThenBoom()

    with pytest.raises(TriageRunnerError):
        run_triage(submission_id, provider_factory=_gtb_factory)

    assert _classification(submission_id) is None

    events = _run_failed_events(submission_id)
    assert len(events) == 1, "expected exactly one triage.run_failed event"
    assert "provider crash on strict retry" in events[0].payload["error"]


def test_unknown_submission_run_failed_has_no_submission_id():
    """run_triage on a nonexistent submission_id raises TriageRunnerError AND
    records a triage.run_failed event with submission_id=None (never writes an
    FK to a nonexistent row)."""
    ghost_id = str(uuid.uuid4())

    with pytest.raises(TriageRunnerError, match="not found"):
        run_triage(ghost_id, provider_factory=make_factory(_seq()))

    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "triage.run_failed",
            )
        ).all()
    assert len(events) == 1
    # submission_id must be None — the FK must not reference the nonexistent row.
    assert events[0].submission_id is None
