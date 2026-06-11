"""Stage 2 jurisdictional gate runner — run_gates() end to end with stubbed
providers (no SDK ever runs; the audit-log path stays under test)."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

import pytest
from sqlalchemy import select

from api.stages import initialize_stages
from db.models import (
    AuditEvent,
    DeidStatus,
    Document,
    DocumentKind,
    GateName,
    JurisdictionalCheck,
    LLMCall,
    StageName,
    Study,
    StudyStatus,
    Submission,
    SubmissionKind,
    SubmissionStage,
    SubmissionStatus,
)
from db.session import SessionLocal
from ingest.storage import write_deidentified
from jurisdictional.runner import (
    GATE_ORDER,
    GATE_SUGGESTION_IDS,
    GateRunnerError,
    assemble_submission_text,
    run_gates,
)
from llm.client import _serialize_messages
from llm.providers.base import ProviderName, ProviderResult
from telemetry.catalog import load_catalog

_VALID_PAYLOAD = json.dumps(
    {
        "result": "yes",
        "evidence_excerpt": "We will conduct a systematic investigation.",
        "reasoning": "Both prongs of 45 CFR 46.102(l) are present.",
        "confidence": "high",
    }
)

_FENCED_PAYLOAD = f"Here is my answer:\n```json\n{_VALID_PAYLOAD}\n```\n"

_GARBAGE = "I am sorry, I cannot produce JSON today."


class _SeqProvider:
    """Returns queued responses in order; falls back to the valid payload
    when the queue is exhausted."""

    def __init__(self, responses: list[str] | None = None) -> None:
        self._responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult:
        self.calls.append(
            {
                "system": system,
                "messages": messages,
                "model": model,
                "max_tokens": max_tokens,
            }
        )
        text = self._responses.pop(0) if self._responses else _VALID_PAYLOAD
        return ProviderResult(text=text, input_tokens=10, output_tokens=5)


def _factory(stub: _SeqProvider) -> Any:
    def _fn(_name: ProviderName) -> _SeqProvider:
        return stub

    return _fn


def _seed_submission(
    docs: list[tuple[DocumentKind, str, str]] | None = None,
) -> str:
    """Create Study → Submission (+ stage rows) → Documents with real
    de-identified JSON blobs in the tmp STORAGE_DIR. Returns submission id."""
    with SessionLocal() as s:
        study = Study(title="t", pi_name="pi", status=StudyStatus.ACTIVE)
        s.add(study)
        s.flush()
        sub = Submission(
            study_id=study.id,
            kind=SubmissionKind.INITIAL,
            status=SubmissionStatus.DEIDENTIFIED,
        )
        s.add(sub)
        s.flush()
        initialize_stages(s, sub.id)
        s.commit()
        submission_id = sub.id

    for kind, filename, text in docs or []:
        document_id = str(uuid.uuid4())
        locator = write_deidentified(
            submission_id,
            document_id,
            json.dumps(
                {
                    "redacted_text": text,
                    "presidio_spans": [],
                    "llm_added_spans": [],
                    "needs_human_review": False,
                    "llm_call_ids": [],
                    "error_message": None,
                }
            ),
        )
        with SessionLocal() as s:
            s.add(
                Document(
                    id=document_id,
                    submission_id=submission_id,
                    kind=kind,
                    filename=filename,
                    original_path="unused",
                    deidentified_path=locator,
                    deid_status=DeidStatus.DONE,
                )
            )
            s.commit()
    return submission_id


def _default_docs() -> list[tuple[DocumentKind, str, str]]:
    return [
        (DocumentKind.PROTOCOL, "protocol.pdf", "A systematic investigation."),
        (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
    ]


def _checks_by_gate(submission_id: str) -> dict[str, JurisdictionalCheck]:
    with SessionLocal() as s:
        rows = s.scalars(
            select(JurisdictionalCheck).where(
                JurisdictionalCheck.submission_id == submission_id
            )
        ).all()
        s.expunge_all()
    return {r.gate: r for r in rows}


def test_happy_path_writes_checks_audit_signal_and_stage():
    submission_id = _seed_submission(_default_docs())
    stub = _SeqProvider()
    run_gates(submission_id, provider_factory=_factory(stub))

    checks = _checks_by_gate(submission_id)
    assert set(checks) == {g for g in GATE_ORDER}
    for check in checks.values():
        assert check.result == "yes"
        assert check.evidence_excerpt == "We will conduct a systematic investigation."
        assert check.reasoning == "Both prongs of 45 CFR 46.102(l) are present."
        assert check.confidence == "high"
        assert check.llm_call_id is not None
        assert check.analyst_decision is None

    assert checks[GateName.IS_RESEARCH].prompt_version == "v1"
    assert checks[GateName.HUMAN_SUBJECTS].prompt_version == "v1"
    assert checks[GateName.INSTITUTION_ENGAGED].prompt_version == "v2"
    assert checks[GateName.IS_RESEARCH].citation_section_id == "45_CFR_46.102(l)"
    assert checks[GateName.HUMAN_SUBJECTS].citation_section_id == "45_CFR_46.102(e)"
    assert (
        checks[GateName.INSTITUTION_ENGAGED].citation_section_id
        == "OHRP_GUIDANCE_engagement"
    )

    # Document-kind headers in the assembled prompt text.
    first_user_prompt = stub.calls[0]["messages"][0]["content"]
    assert "=== protocol: protocol.pdf ===" in first_user_prompt
    assert "=== consent: consent.pdf ===" in first_user_prompt

    with SessionLocal() as s:
        gate_ran = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "juris.gate_ran")
        ).all()
        assert len(gate_ran) == 3
        by_gate = {e.payload["gate"]: e.payload for e in gate_ran}
        for gate in GATE_ORDER:
            assert by_gate[gate]["result"] == "yes"
            assert by_gate[gate]["llm_call_id"] == checks[gate].llm_call_id

        surfaced = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "signal.suggestion_surfaced"
            )
        ).all()
        assert len(surfaced) == 3
        by_sid = {e.payload["suggestion_id"]: e.payload for e in surfaced}
        for gate in GATE_ORDER:
            payload = by_sid[GATE_SUGGESTION_IDS[gate]]
            assert payload["outcome_code"] == "yes"
            assert payload["llm_call_id"] == checks[gate].llm_call_id
            assert payload["suggestion_version"] == load_catalog().version

        stage = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == submission_id,
                SubmissionStage.stage_name == StageName.JURISDICTIONAL.value,
            )
        ).one()
        assert stage.entered_at is not None


def test_sections_referenced_recorded_on_llm_calls():
    submission_id = _seed_submission(_default_docs())
    run_gates(submission_id, provider_factory=_factory(_SeqProvider()))

    with SessionLocal() as s:
        rows = s.scalars(
            select(LLMCall).where(LLMCall.submission_id == submission_id)
        ).all()
        by_prompt = {r.prompt_id: r for r in rows}
    assert len(by_prompt) == 3
    assert by_prompt["jurisdictional_is_research"].sections_referenced == [
        "45_CFR_46.102(l)"
    ]
    assert by_prompt["jurisdictional_human_subjects"].sections_referenced == [
        "45_CFR_46.102(e)"
    ]
    assert by_prompt["jurisdictional_institution_engaged"].sections_referenced == [
        "OHRP_GUIDANCE_engagement"
    ]


def test_malformed_then_valid_on_strict_retry():
    submission_id = _seed_submission(_default_docs())
    stub = _SeqProvider([_GARBAGE, _VALID_PAYLOAD])
    run_gates(submission_id, provider_factory=_factory(stub))

    # Gate A burned two calls (plain + strict); gates B and C one each.
    with SessionLocal() as s:
        calls = s.scalars(
            select(LLMCall).where(LLMCall.submission_id == submission_id)
        ).all()
        assert len(calls) == 4
        gate_a_calls = [c for c in calls if c.prompt_id == "jurisdictional_is_research"]
        assert len(gate_a_calls) == 2

    check = _checks_by_gate(submission_id)[GateName.IS_RESEARCH]
    assert check.result == "yes"

    # The second rendered prompt the stub saw was the strict variant.
    assert "CRITICAL: your previous reply" in stub.calls[1]["messages"][0]["content"]

    # The recorded llm_call_id is the SECOND (strict) call: its input_hash
    # matches the strict call's serialized input, not the first call's.
    def _input_hash(call_kwargs: dict[str, Any]) -> str:
        blob = _serialize_messages(call_kwargs["messages"], call_kwargs["system"])
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    with SessionLocal() as s:
        recorded = s.get(LLMCall, check.llm_call_id)
        assert recorded.input_hash == _input_hash(stub.calls[1])
        assert recorded.input_hash != _input_hash(stub.calls[0])


def test_malformed_twice_records_needs_review():
    submission_id = _seed_submission(_default_docs())
    stub = _SeqProvider([_GARBAGE, _GARBAGE])
    run_gates(submission_id, provider_factory=_factory(stub))

    check = _checks_by_gate(submission_id)[GateName.IS_RESEARCH]
    assert check.result == "needs_review"
    assert check.reasoning == "model output unparseable after strict retry"
    assert check.evidence_excerpt is None
    assert check.confidence is None
    assert check.llm_call_id is not None

    # Other gates still ran and parsed.
    checks = _checks_by_gate(submission_id)
    assert checks[GateName.HUMAN_SUBJECTS].result == "yes"
    assert checks[GateName.INSTITUTION_ENGAGED].result == "yes"

    with SessionLocal() as s:
        surfaced = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "signal.suggestion_surfaced"
            )
        ).all()
        by_sid = {e.payload["suggestion_id"]: e.payload for e in surfaced}
    assert by_sid["juris.gate.is_research"]["outcome_code"] == "needs_review"


def test_code_fenced_json_parses_without_retry():
    submission_id = _seed_submission(_default_docs())
    stub = _SeqProvider([_FENCED_PAYLOAD, _FENCED_PAYLOAD, _FENCED_PAYLOAD])
    run_gates(submission_id, provider_factory=_factory(stub))

    assert len(stub.calls) == 3  # no strict retries
    checks = _checks_by_gate(submission_id)
    assert all(c.result == "yes" for c in checks.values())


def test_no_deidentified_documents_raises():
    submission_id = _seed_submission(docs=[])
    with pytest.raises(GateRunnerError):
        run_gates(submission_id, provider_factory=_factory(_SeqProvider()))


def test_pending_deid_documents_do_not_count():
    submission_id = _seed_submission(docs=[])
    with SessionLocal() as s:
        s.add(
            Document(
                submission_id=submission_id,
                kind=DocumentKind.PROTOCOL,
                filename="p.pdf",
                original_path="unused",
                deid_status=DeidStatus.PENDING,
            )
        )
        s.commit()
        with pytest.raises(GateRunnerError):
            assemble_submission_text(s, submission_id)


def test_rerun_replaces_undecided_checks_in_place():
    submission_id = _seed_submission(_default_docs())
    run_gates(submission_id, provider_factory=_factory(_SeqProvider()))
    first = {g: c.llm_call_id for g, c in _checks_by_gate(submission_id).items()}

    run_gates(submission_id, provider_factory=_factory(_SeqProvider()))
    checks = _checks_by_gate(submission_id)
    assert len(checks) == 3  # no duplicate rows — unique constraint holds
    for gate, check in checks.items():
        assert check.llm_call_id != first[gate]  # LLM fields replaced in place


def test_rerun_with_terminal_analyst_decision_raises():
    """A gate with a terminal (yes/no) analyst decision blocks the whole run."""
    submission_id = _seed_submission(_default_docs())
    run_gates(submission_id, provider_factory=_factory(_SeqProvider()))

    with SessionLocal() as s:
        row = s.scalars(
            select(JurisdictionalCheck).where(
                JurisdictionalCheck.submission_id == submission_id,
                JurisdictionalCheck.gate == GateName.IS_RESEARCH.value,
            )
        ).one()
        row.analyst_decision = "yes"
        row.analyst_action = "accept"
        s.commit()

    stub = _SeqProvider()
    with pytest.raises(GateRunnerError):
        run_gates(submission_id, provider_factory=_factory(stub))
    assert stub.calls == []  # refused before burning any LLM calls


def test_rerun_with_needs_review_resets_analyst_fields():
    """A gate with a needs_review analyst decision is re-runnable; the re-run
    resets analyst_* fields to NULL so the fresh LLM result awaits a fresh
    HITL decision."""
    submission_id = _seed_submission(_default_docs())
    run_gates(submission_id, provider_factory=_factory(_SeqProvider()))

    # Manually set analyst_decision = needs_review on IS_RESEARCH.
    with SessionLocal() as s:
        row = s.scalars(
            select(JurisdictionalCheck).where(
                JurisdictionalCheck.submission_id == submission_id,
                JurisdictionalCheck.gate == GateName.IS_RESEARCH.value,
            )
        ).one()
        original_llm_call_id = row.llm_call_id
        row.analyst_decision = "needs_review"
        row.analyst_action = "needs_clarification"
        row.analyst_reason_code = "evidence_insufficient"
        s.commit()

    # Re-run should succeed (needs_review is non-terminal).
    stub = _SeqProvider()
    run_gates(submission_id, provider_factory=_factory(stub))
    assert stub.calls != []  # LLM calls were made

    # Analyst fields reset to NULL; LLM fields replaced.
    checks = _checks_by_gate(submission_id)
    check = checks[GateName.IS_RESEARCH]
    assert check.analyst_decision is None
    assert check.analyst_action is None
    assert check.analyst_reason_code is None
    assert check.analyst_decided_at is None
    assert check.llm_call_id != original_llm_call_id  # fresh LLM result


def test_unknown_submission_raises():
    with pytest.raises(GateRunnerError):
        run_gates(str(uuid.uuid4()), provider_factory=_factory(_SeqProvider()))


# ---------------------------------------------------------------------------
# Per-gate failure handling (review item 1)
# ---------------------------------------------------------------------------


class _ErrorOnGateB:
    """Provider that succeeds for gates A and C but raises on gate B."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._gate_b_prompt_id = "jurisdictional_human_subjects"

    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult:
        self.calls.append({"system": system, "messages": messages})
        # Detect gate B by examining the system prompt content (unique per module).
        if "human subjects" in system.lower() or "human subject" in system.lower():
            raise RuntimeError("simulated provider error for gate B")
        return ProviderResult(text=_VALID_PAYLOAD, input_tokens=10, output_tokens=5)


def _factory_err(stub: _ErrorOnGateB) -> Any:
    def _fn(_name: ProviderName) -> _ErrorOnGateB:
        return stub

    return _fn


def test_gate_failure_continues_remaining_gates_and_raises_at_end():
    """Gate B fails → gate A and gate C checks exist; juris.gate_failed audit
    row for gate B; GateRunnerError raised after all gates attempted."""
    submission_id = _seed_submission(_default_docs())

    # Identify which gate is HUMAN_SUBJECTS in GATE_ORDER (gate B = index 1).
    gate_a = GATE_ORDER[0]  # IS_RESEARCH
    gate_b = GATE_ORDER[1]  # HUMAN_SUBJECTS
    gate_c = GATE_ORDER[2]  # INSTITUTION_ENGAGED

    # Override: use a provider whose `send` raises on HUMAN_SUBJECTS system prompt.
    # We need to inspect the system prompt; re-use the module mapping from runner.
    from jurisdictional.runner import _GATE_PROMPT_MODULES

    gate_b_system = _GATE_PROMPT_MODULES[gate_b].SYSTEM

    class _FailOnGateBProvider:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def send(
            self,
            *,
            system: str,
            messages: list[dict[str, Any]],
            model: str,
            max_tokens: int,
        ) -> ProviderResult:
            self.calls.append(system)
            if system == gate_b_system:
                raise RuntimeError("simulated provider error for gate B")
            return ProviderResult(
                text=_VALID_PAYLOAD, input_tokens=10, output_tokens=5
            )

    stub = _FailOnGateBProvider()

    def _pf(_name: ProviderName) -> _FailOnGateBProvider:
        return stub

    with pytest.raises(GateRunnerError, match="gate_failed"):
        run_gates(submission_id, provider_factory=_pf)

    # Gate A and gate C checks must exist.
    checks = _checks_by_gate(submission_id)
    assert gate_a in checks, "gate A check should exist even though gate B failed"
    assert gate_c in checks, "gate C check should exist even though gate B failed"
    assert gate_b not in checks, "gate B check should not exist (LLM call never returned)"

    # juris.gate_failed audit row for gate B with error payload.
    with SessionLocal() as s:
        failed_events = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "juris.gate_failed")
        ).all()
    assert len(failed_events) == 1
    evt = failed_events[0]
    assert evt.payload["gate"] == gate_b
    assert "simulated provider error" in evt.payload["error"]


# ---------------------------------------------------------------------------
# Text budget truncation (review item 2)
# ---------------------------------------------------------------------------


def test_text_budget_truncates_and_run_still_completes():
    """Assembled text exceeding MAX_SUBMISSION_TEXT_CHARS is truncated,
    the truncation marker is present, and run_gates still succeeds."""
    from jurisdictional.runner import MAX_SUBMISSION_TEXT_CHARS

    # Build a doc whose text alone exceeds the budget.
    big_text = "A" * (MAX_SUBMISSION_TEXT_CHARS + 50_000)
    submission_id = _seed_submission(
        [(DocumentKind.PROTOCOL, "big.pdf", big_text)]
    )

    stub = _SeqProvider()
    run_gates(submission_id, provider_factory=_factory(stub))

    # The first user prompt passed to the stub must contain the truncation marker.
    first_prompt = stub.calls[0]["messages"][0]["content"]
    assert "=== TRUNCATED: submission text exceeded budget ===" in first_prompt
    # The SUBMISSION block inside the rendered prompt must not exceed the budget
    # (plus a small allowance for the header/footer lines added by the renderer).
    # We verify by counting "A" characters — the big doc text — in the prompt;
    # it must be less than the original big_text length.
    assert "A" * (MAX_SUBMISSION_TEXT_CHARS + 50_000) not in first_prompt, (
        "full untruncated text should not be present in the rendered prompt"
    )

    # Run still produced all three check rows.
    checks = _checks_by_gate(submission_id)
    assert set(checks) == {g for g in GATE_ORDER}


def test_no_deid_docs_emits_run_failed_audit_event():
    """run_gates with no de-identified documents must raise GateRunnerError
    AND record a juris.run_failed audit event so the submission does not
    appear queued forever in the UI."""
    # Seed a submission with NO de-identified documents.
    submission_id = _seed_submission([])

    with pytest.raises(GateRunnerError):
        run_gates(submission_id, provider_factory=_factory(_SeqProvider()))

    with SessionLocal() as s:
        failed_events = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "juris.run_failed",
                AuditEvent.submission_id == submission_id,
            )
        ).all()
    assert len(failed_events) == 1, (
        "expected exactly one juris.run_failed audit event"
    )
    assert "error" in failed_events[0].payload
