"""Stage 2 analyst gate decisions — decide_gate() end to end against
fabricated checks (no LLM involved; the audit/signal path stays under test)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from api.stages import initialize_stages
from db.models import (
    AnalystAction,
    AuditEvent,
    GateName,
    GateResult,
    JurisdictionalCheck,
    StageApplicability,
    StageName,
    Study,
    StudyStatus,
    Submission,
    SubmissionKind,
    SubmissionStage,
    SubmissionStatus,
)
from db.session import SessionLocal
from jurisdictional.decisions import (
    SHORT_CIRCUIT,
    GateAlreadyDecidedError,
    GateDecisionError,
    decide_gate,
)
from telemetry.catalog import load_catalog

_DOWNSTREAM = (StageName.TRIAGE, StageName.REVIEW)


def _seed(results: dict[GateName, str] | None = None) -> str:
    """Study → Submission (+ stage rows) → one JurisdictionalCheck per gate
    with the given LLM results (default all 'yes'). Returns submission id."""
    if results is None:
        results = {g: "yes" for g in GateName}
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
        for gate, result in results.items():
            s.add(
                JurisdictionalCheck(
                    submission_id=sub.id,
                    gate=gate,
                    result=result,
                    evidence_excerpt="A systematic investigation.",
                    reasoning="fabricated for test",
                    confidence="high",
                )
            )
        s.commit()
        return sub.id


def _decide(
    submission_id: str,
    gate: GateName,
    action: AnalystAction,
    decision: GateResult,
    reason_code: str | None = None,
) -> JurisdictionalCheck:
    with SessionLocal() as s:
        check = decide_gate(
            s,
            submission_id=submission_id,
            gate=gate,
            action=action,
            decision=decision,
            reason_code=reason_code,
            user_id="analyst-1",
        )
        s.commit()
        s.refresh(check)
        s.expunge(check)
    return check


def _stages(submission_id: str) -> dict[str, SubmissionStage]:
    with SessionLocal() as s:
        rows = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == submission_id
            )
        ).all()
        s.expunge_all()
    return {r.stage_name: r for r in rows}


def _events(event_type: str) -> list[AuditEvent]:
    with SessionLocal() as s:
        rows = s.scalars(
            select(AuditEvent)
            .where(AuditEvent.event_type == event_type)
            .order_by(AuditEvent.timestamp, AuditEvent.id)
        ).all()
        s.expunge_all()
    return rows


def _event_count() -> int:
    with SessionLocal() as s:
        return len(s.scalars(select(AuditEvent)).all())


# ---------------------------------------------------------------------------
# Accept paths
# ---------------------------------------------------------------------------


def test_accept_yes_all_three_completes_stage_and_activates_triage():
    submission_id = _seed()
    for gate in GateName:
        check = _decide(submission_id, gate, AnalystAction.ACCEPT, GateResult.YES)
        assert check.analyst_decision == "yes"
        assert check.analyst_action == "accept"
        assert check.analyst_reason_code is None  # NULL on row for bare accept
        assert check.analyst_decided_at is not None

    stages = _stages(submission_id)
    assert stages[StageName.JURISDICTIONAL.value].completed_at is not None
    triage = stages[StageName.TRIAGE.value]
    assert triage.applicability == StageApplicability.APPLICABLE.value
    assert triage.entered_at is None  # entered_at is the triage runner's job (R4)

    decided = _events("juris.gate_decided")
    assert len(decided) == 3
    assert {e.payload["gate"] for e in decided} == {g.value for g in GateName}
    for e in decided:
        assert e.payload["action"] == "accept"
        assert e.payload["decision"] == "yes"
        assert e.payload["reason_code"] is None
        assert e.user_id == "analyst-1"

    dispositioned = _events("signal.suggestion_dispositioned")
    assert len(dispositioned) == 3
    for e in dispositioned:
        assert e.payload["action"] == "accept"
        # Signal default for accept-without-reason; row stays NULL.
        assert e.payload["reason_code"] == "analyst_judgment"
        assert e.payload["latency_to_action_ms"] >= 0
        assert e.payload["suggestion_version"] == load_catalog().version
    assert {e.payload["suggestion_id"] for e in dispositioned} == {
        f"juris.gate.{g}" for g in GateName
    }

    assert _events("stage.applicability_short_circuit") == []
    assert _events("stage.applicability_override") == []

    # stage.applicability_activated emitted when triage flips to applicable
    activated = _events("stage.applicability_activated")
    assert len(activated) == 1
    assert activated[0].payload["stage"] == "triage"
    assert activated[0].payload["activated_by"] == "jurisdictional_complete"


def test_accept_no_short_circuits_downstream_stages():
    submission_id = _seed({GateName.IS_RESEARCH: "no"})
    _decide(submission_id, GateName.IS_RESEARCH, AnalystAction.ACCEPT, GateResult.NO)

    decided = _events("juris.gate_decided")
    assert len(decided) == 1
    source_event_id = decided[0].id

    stages = _stages(submission_id)
    for stage_name in _DOWNSTREAM:
        stage = stages[stage_name.value]
        assert stage.applicability == StageApplicability.NOT_APPLICABLE.value
        assert stage.reason_text == (
            "short-circuited by jurisdictional gate 'is_research' decision "
            "'no' → outcome 'not_research'"
        )
        assert stage.short_circuit_source_event_id == source_event_id
    assert stages[StageName.JURISDICTIONAL.value].completed_at is not None
    # Stage 5 stays applicable-track — the outcome is drafted at R6.
    assert (
        stages[StageName.DETERMINATION.value].applicability
        == StageApplicability.PENDING.value
    )

    short_circuits = _events("stage.applicability_short_circuit")
    assert len(short_circuits) == len(_DOWNSTREAM)
    assert {e.payload["stage"] for e in short_circuits} == {
        s.value for s in _DOWNSTREAM
    }
    for e in short_circuits:
        assert e.payload["gate"] == "is_research"
        assert e.payload["outcome"] == "not_research"
        assert e.payload["source_event_id"] == source_event_id

    dispositioned = _events("signal.suggestion_dispositioned")
    assert len(dispositioned) == 1
    assert dispositioned[0].payload["action"] == "accept"
    assert _events("stage.applicability_override") == []


# ---------------------------------------------------------------------------
# Override path — both events, never merged (design.md §21.9)
# ---------------------------------------------------------------------------


def test_override_emits_workflow_and_signal_events():
    submission_id = _seed({GateName.HUMAN_SUBJECTS: "no"})
    check = _decide(
        submission_id,
        GateName.HUMAN_SUBJECTS,
        AnalystAction.OVERRIDE,
        GateResult.YES,
        reason_code="false_positive",
    )
    assert check.analyst_decision == "yes"
    assert check.analyst_action == "override"
    assert check.analyst_reason_code == "false_positive"
    assert check.result == "no"  # LLM result untouched

    overrides = _events("stage.applicability_override")
    assert len(overrides) == 1
    assert overrides[0].payload == {
        "gate": "human_subjects",
        "llm_result": "no",
        "analyst_decision": "yes",
    }

    dispositioned = _events("signal.suggestion_dispositioned")
    assert len(dispositioned) == 1
    assert dispositioned[0].payload["action"] == "override"
    assert dispositioned[0].payload["reason_code"] == "false_positive"
    assert dispositioned[0].payload["suggestion_id"] == "juris.gate.human_subjects"

    # Overridden to yes → no short-circuit.
    assert _events("stage.applicability_short_circuit") == []


# ---------------------------------------------------------------------------
# Validation errors
# ---------------------------------------------------------------------------


def test_override_without_reason_code_raises():
    submission_id = _seed({GateName.IS_RESEARCH: "no"})
    with pytest.raises(GateDecisionError, match="reason_code is required"):
        _decide(
            submission_id, GateName.IS_RESEARCH, AnalystAction.OVERRIDE, GateResult.YES
        )
    check = _check(submission_id, GateName.IS_RESEARCH)
    assert check.analyst_decision is None  # nothing written


def test_needs_clarification_without_reason_code_raises():
    submission_id = _seed()
    with pytest.raises(GateDecisionError, match="reason_code is required"):
        _decide(
            submission_id,
            GateName.IS_RESEARCH,
            AnalystAction.NEEDS_CLARIFICATION,
            GateResult.NEEDS_REVIEW,
        )


def test_unknown_reason_code_raises():
    submission_id = _seed()
    with pytest.raises(GateDecisionError, match="not in the suggestion catalog"):
        _decide(
            submission_id,
            GateName.IS_RESEARCH,
            AnalystAction.OVERRIDE,
            GateResult.NO,
            reason_code="vibes",
        )


def test_accept_with_mismatched_decision_raises():
    submission_id = _seed()  # LLM said yes
    with pytest.raises(GateDecisionError, match="accept requires"):
        _decide(
            submission_id, GateName.IS_RESEARCH, AnalystAction.ACCEPT, GateResult.NO
        )


def test_override_with_matching_decision_raises():
    submission_id = _seed()  # LLM said yes
    with pytest.raises(GateDecisionError, match="override requires"):
        _decide(
            submission_id,
            GateName.IS_RESEARCH,
            AnalystAction.OVERRIDE,
            GateResult.YES,
            reason_code="false_positive",
        )


def test_decide_before_run_raises():
    submission_id = _seed(results={})  # stage rows but no checks
    with pytest.raises(GateDecisionError, match="has not been run"):
        _decide(
            submission_id, GateName.IS_RESEARCH, AnalystAction.ACCEPT, GateResult.YES
        )


def test_redecide_terminal_yes_raises_and_writes_no_extra_events():
    """Terminal 'yes' decisions are immutable — re-deciding raises."""
    submission_id = _seed()
    _decide(submission_id, GateName.IS_RESEARCH, AnalystAction.ACCEPT, GateResult.YES)
    before = _event_count()
    with pytest.raises(GateAlreadyDecidedError, match="immutable"):
        _decide(
            submission_id,
            GateName.IS_RESEARCH,
            AnalystAction.OVERRIDE,
            GateResult.NO,
            reason_code="false_positive",
        )
    assert _event_count() == before
    check = _check(submission_id, GateName.IS_RESEARCH)
    assert check.analyst_action == "accept"  # original decision untouched


def test_redecide_terminal_no_raises_and_writes_no_extra_events():
    """Terminal 'no' decisions are immutable — re-deciding raises."""
    submission_id = _seed({GateName.IS_RESEARCH: "no"})
    _decide(submission_id, GateName.IS_RESEARCH, AnalystAction.ACCEPT, GateResult.NO)
    before = _event_count()
    with pytest.raises(GateAlreadyDecidedError, match="immutable"):
        _decide(
            submission_id,
            GateName.IS_RESEARCH,
            AnalystAction.OVERRIDE,
            GateResult.YES,
            reason_code="false_positive",
        )
    assert _event_count() == before
    check = _check(submission_id, GateName.IS_RESEARCH)
    assert check.analyst_action == "accept"  # original decision untouched


# ---------------------------------------------------------------------------
# needs_clarification semantics
# ---------------------------------------------------------------------------


def test_needs_clarification_forces_needs_review():
    submission_id = _seed()  # LLM said yes
    check = _decide(
        submission_id,
        GateName.HUMAN_SUBJECTS,
        AnalystAction.NEEDS_CLARIFICATION,
        GateResult.YES,  # passed decision is ignored — forced to needs_review
        reason_code="evidence_insufficient",
    )
    assert check.analyst_decision == "needs_review"
    assert check.analyst_action == "needs_clarification"

    decided = _events("juris.gate_decided")
    assert decided[0].payload["decision"] == "needs_review"
    dispositioned = _events("signal.suggestion_dispositioned")
    assert dispositioned[0].payload["action"] == "needs_clarification"
    assert _events("stage.applicability_short_circuit") == []


def test_mixed_needs_clarification_leaves_stage_incomplete():
    """Completion requires all three gates decided 'yes' — a needs_review
    decision is not a terminal yes, so the stage stays open."""
    submission_id = _seed()
    _decide(submission_id, GateName.IS_RESEARCH, AnalystAction.ACCEPT, GateResult.YES)
    _decide(
        submission_id,
        GateName.HUMAN_SUBJECTS,
        AnalystAction.NEEDS_CLARIFICATION,
        GateResult.NEEDS_REVIEW,
        reason_code="evidence_insufficient",
    )
    _decide(
        submission_id,
        GateName.INSTITUTION_ENGAGED,
        AnalystAction.ACCEPT,
        GateResult.YES,
    )

    stages = _stages(submission_id)
    assert stages[StageName.JURISDICTIONAL.value].completed_at is None
    assert (
        stages[StageName.TRIAGE.value].applicability
        == StageApplicability.PENDING.value
    )


def test_needs_review_is_redecidable_with_accept():
    """needs_clarification → needs_review is non-terminal; the gate may be
    re-decided once the analyst has obtained clarification.  Fields are
    overwritten and fresh audit/signal events are emitted."""
    submission_id = _seed()  # LLM said yes
    # First decision: analyst punts to clarification.
    _decide(
        submission_id,
        GateName.IS_RESEARCH,
        AnalystAction.NEEDS_CLARIFICATION,
        GateResult.NEEDS_REVIEW,
        reason_code="evidence_insufficient",
    )
    before = _event_count()

    # Re-decide after clarification obtained: accept the LLM result.
    check = _decide(
        submission_id, GateName.IS_RESEARCH, AnalystAction.ACCEPT, GateResult.YES
    )
    assert check.analyst_decision == "yes"
    assert check.analyst_action == "accept"

    # Fresh events emitted: one more gate_decided + one more dispositioned.
    assert _event_count() == before + 2
    decided = _events("juris.gate_decided")
    assert decided[-1].payload["decision"] == "yes"
    assert decided[-1].payload["action"] == "accept"


def test_needs_review_is_redecidable_with_override():
    """needs_review gate can also be re-decided via override."""
    submission_id = _seed({GateName.IS_RESEARCH: "yes"})
    _decide(
        submission_id,
        GateName.IS_RESEARCH,
        AnalystAction.NEEDS_CLARIFICATION,
        GateResult.NEEDS_REVIEW,
        reason_code="evidence_insufficient",
    )

    check = _decide(
        submission_id,
        GateName.IS_RESEARCH,
        AnalystAction.OVERRIDE,
        GateResult.NO,
        reason_code="false_positive",
    )
    assert check.analyst_decision == "no"
    assert check.analyst_action == "override"

    # Short-circuit should have fired.
    short_circuits = _events("stage.applicability_short_circuit")
    assert len(short_circuits) == len(_DOWNSTREAM)


# ---------------------------------------------------------------------------
# Re-short-circuit semantics — last-writer-wins
# ---------------------------------------------------------------------------


def test_double_short_circuit_is_last_writer_wins():
    submission_id = _seed(
        {GateName.IS_RESEARCH: "no", GateName.HUMAN_SUBJECTS: "no"}
    )
    _decide(submission_id, GateName.IS_RESEARCH, AnalystAction.ACCEPT, GateResult.NO)
    first_completed = _stages(submission_id)[
        StageName.JURISDICTIONAL.value
    ].completed_at
    assert first_completed is not None

    _decide(
        submission_id, GateName.HUMAN_SUBJECTS, AnalystAction.ACCEPT, GateResult.NO
    )

    decided = _events("juris.gate_decided")
    second_event_id = next(
        e.id for e in decided if e.payload["gate"] == "human_subjects"
    )
    stages = _stages(submission_id)
    for stage_name in _DOWNSTREAM:
        stage = stages[stage_name.value]
        # Still exactly not_applicable — no duplicate-flip damage.
        assert stage.applicability == StageApplicability.NOT_APPLICABLE.value
        # Row re-stamped with the newer gate's reason + source event.
        assert "'human_subjects'" in stage.reason_text
        assert "'nhsr'" in stage.reason_text
        assert stage.short_circuit_source_event_id == second_event_id
    # completed_at set once, never moved.
    assert (
        stages[StageName.JURISDICTIONAL.value].completed_at == first_completed
    )

    # Audit trail keeps both flips: one event per downstream stage, per short-circuit.
    short_circuits = _events("stage.applicability_short_circuit")
    assert len(short_circuits) == 2 * len(_DOWNSTREAM)
    assert sum(1 for e in short_circuits if e.payload["gate"] == "is_research") == len(_DOWNSTREAM)
    assert sum(1 for e in short_circuits if e.payload["gate"] == "human_subjects") == len(_DOWNSTREAM)


def test_short_circuit_outcomes_per_gate():
    assert SHORT_CIRCUIT[GateName.IS_RESEARCH].outcome == "not_research"
    assert SHORT_CIRCUIT[GateName.HUMAN_SUBJECTS].outcome == "nhsr"
    assert SHORT_CIRCUIT[GateName.INSTITUTION_ENGAGED].outcome == "not_engaged"
    for spec in SHORT_CIRCUIT.values():
        # Triage and review only. Stage 5 stays pending because it is where
        # the short-circuit outcome is recorded, and there is no Stage 6 to
        # flip (decision D2, 2026-09-14).
        assert spec.stages_na == (StageName.TRIAGE, StageName.REVIEW)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _check(submission_id: str, gate: GateName) -> JurisdictionalCheck:
    with SessionLocal() as s:
        row = s.scalars(
            select(JurisdictionalCheck).where(
                JurisdictionalCheck.submission_id == submission_id,
                JurisdictionalCheck.gate == gate.value,
            )
        ).one()
        s.expunge(row)
    return row
