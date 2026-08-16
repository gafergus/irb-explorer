"""Steer-and-rerun for the jurisdictional gates.

"There is NO chat with the LLM regarding anything on the jurisdictional
gates." The gates were registered as rerunnable, and `rerun_with_steer`
refused every type except `REVIEW_CHECK` with "not implemented yet" — so an
analyst could record feedback on a gate and nothing would ever come of it.

That matters more at Stage 2 than at Stage 4: a confirmed "no" at a gate
short-circuits Stages 3, 4 and 6. The place where a wrong answer costs the
most had the least recourse.

The safety tests here are the load-bearing ones: a gate the analyst has
already decided must not be re-runnable, and revision 0 must survive.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from db.models import (
    DocumentKind,
    ElementFeedback,
    ElementRevision,
    ElementType,
    GateName,
    GateResult,
    JurisdictionalCheck,
)
from db.session import SessionLocal
from feedback import service
from llm_stub import _SeqProvider, make_factory, seed_submission


def _gate_payload(result: str = "yes", *, reasoning: str = "Original.") -> str:
    return json.dumps(
        {
            "result": result,
            "evidence_excerpt": "The protocol describes the study procedures.",
            "reasoning": reasoning,
            "confidence": "high",
        }
    )


_REVISED = _gate_payload("no", reasoning="On re-reading, this is not research.")

#: The gate prompt reads the submission text, so the seed needs documents.
_DOCS = [
    (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
    (
        DocumentKind.PROTOCOL,
        "protocol.pdf",
        "The protocol describes the study procedures.",
    ),
]


def _seed_gate(
    result: str = "yes",
    *,
    gate: str = GateName.IS_RESEARCH.value,
    analyst_decision: str | None = None,
) -> tuple[str, str]:
    """A submission with one gate row. Returns (submission_id, gate_row_id)."""
    submission_id = seed_submission(_DOCS, applicable_stage=None)
    with SessionLocal() as s:
        row = JurisdictionalCheck(
            submission_id=submission_id,
            gate=gate,
            result=result,
            evidence_excerpt="A systematic investigation.",
            reasoning="Original.",
            confidence="high",
            citation_section_id="45_CFR_46.102",
            prompt_version="v1",
            analyst_decision=analyst_decision,
        )
        s.add(row)
        s.commit()
        return submission_id, row.id


def _steer(gate_row_id: str, text: str = "This is a QA activity, not research.") -> str:
    with SessionLocal() as s:
        fb = service.record_feedback(
            s,
            element_type=ElementType.JURISDICTIONAL_CHECK,
            element_id=gate_row_id,
            reason_codes=["false_positive"],
            feedback_text=text,
        )
        s.commit()
        return fb.id


def _rerun(fb_id: str, responses: list[str] | None = None):
    return service.rerun_with_steer(
        feedback_id=fb_id,
        provider_factory=make_factory(
            _SeqProvider(responses or [_REVISED], default=_REVISED)
        ),
    )


# --- it works at all ---------------------------------------------------------


def test_a_gate_can_now_be_steered() -> None:
    """The defect itself: this used to raise SteerNotSupportedError."""
    _sub, gate_id = _seed_gate()
    revision = _rerun(_steer(gate_id))
    assert revision.revision == 1


def test_the_revised_answer_lands_on_the_live_gate_row() -> None:
    _sub, gate_id = _seed_gate("yes")
    _rerun(_steer(gate_id))
    with SessionLocal() as s:
        row = s.get(JurisdictionalCheck, gate_id)
        assert row.result == "no"
        assert "not research" in row.reasoning


def test_revision_zero_survives_the_in_place_update() -> None:
    """Without this the record shows a revised answer and nothing to compare."""
    _sub, gate_id = _seed_gate("yes")
    _rerun(_steer(gate_id))
    with SessionLocal() as s:
        revs = s.scalars(
            select(ElementRevision)
            .where(ElementRevision.element_id == gate_id)
            .order_by(ElementRevision.revision)
        ).all()
        assert [r.revision for r in revs] == [0, 1]
        assert revs[0].payload["result"] == "yes"
        assert revs[1].payload["result"] == "no"
        assert revs[0].is_current is False
        assert revs[1].is_current is True


def test_the_prompt_id_names_the_gate_not_a_check() -> None:
    _sub, gate_id = _seed_gate()
    _rerun(_steer(gate_id))
    with SessionLocal() as s:
        rev = s.scalars(
            select(ElementRevision).where(ElementRevision.revision == 1)
        ).one()
        assert rev.prompt_id == f"gate_{GateName.IS_RESEARCH.value}"


# --- the safety rules --------------------------------------------------------


@pytest.mark.parametrize(
    "decision", [GateResult.YES.value, GateResult.NO.value]
)
def test_a_terminally_decided_gate_refuses_a_steer(decision: str) -> None:
    """Re-running a decided gate would unwind a recorded human decision.

    At Stage 2 that reaches further than the gate: a confirmed "no" has
    already short-circuited Stages 3, 4 and 6.
    """
    _sub, gate_id = _seed_gate(analyst_decision=decision)
    fb_id = _steer(gate_id)
    with pytest.raises(service.ElementLockedError):
        _rerun(fb_id)


def test_a_gate_parked_at_needs_review_can_be_steered() -> None:
    """`needs_review` is exactly the state an analyst parks a gate in when
    they want another look — which is what a steer is."""
    _sub, gate_id = _seed_gate(analyst_decision=GateResult.NEEDS_REVIEW.value)
    assert _rerun(_steer(gate_id)).revision == 1


def test_a_steer_does_not_decide_the_gate() -> None:
    """Hard constraint #3. A steer revises the model's advisory answer; only
    an analyst decides."""
    _sub, gate_id = _seed_gate(analyst_decision=GateResult.NEEDS_REVIEW.value)
    _rerun(_steer(gate_id))
    with SessionLocal() as s:
        assert (
            s.get(JurisdictionalCheck, gate_id).analyst_decision
            == GateResult.NEEDS_REVIEW.value
        )


def test_a_steer_without_text_is_refused() -> None:
    """Reason codes alone do not tell the model what to reconsider."""
    _sub, gate_id = _seed_gate()
    with SessionLocal() as s:
        fb = service.record_feedback(
            s,
            element_type=ElementType.JURISDICTIONAL_CHECK,
            element_id=gate_id,
            reason_codes=["false_positive"],
            feedback_text="",
        )
        s.commit()
        fb_id = fb.id
    with pytest.raises(service.FeedbackError):
        _rerun(fb_id)


def test_the_round_cap_applies_to_gates_too() -> None:
    """The cap is the safeguard against arguing an answer into existence."""
    from settings.models import FeedbackSettings
    from settings.store import SettingsGroup, set_group

    set_group(SettingsGroup.FEEDBACK, FeedbackSettings(max_steer_rounds=1))
    _sub, gate_id = _seed_gate()
    _rerun(_steer(gate_id))
    with pytest.raises(service.SteerRoundsExhaustedError):
        _rerun(_steer(gate_id))


# --- the trail ---------------------------------------------------------------


def test_the_rerun_is_audit_logged_with_the_gate_named() -> None:
    from db.models import AuditEvent

    sub_id, gate_id = _seed_gate()
    _rerun(_steer(gate_id))
    with SessionLocal() as s:
        event = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "feedback.rerun_completed",
                AuditEvent.submission_id == sub_id,
            )
        ).one()
        assert event.payload["element_type"] == ElementType.JURISDICTIONAL_CHECK.value
        assert event.payload["gate"] == GateName.IS_RESEARCH.value
        # A gate reports `result` where a check reports `outcome`; the audit
        # shape stays the same either way.
        assert event.payload["outcome"] == "no"


def test_the_feedback_row_records_which_call_it_superseded() -> None:
    _sub, gate_id = _seed_gate()
    fb_id = _steer(gate_id)
    _rerun(fb_id)
    with SessionLocal() as s:
        fb = s.get(ElementFeedback, fb_id)
        assert fb.steer_applied is True
        assert fb.rerun_llm_call_id


def test_the_steer_reaches_the_model_with_its_guardrail() -> None:
    """The analyst's words must arrive as a correction, never as evidence."""
    seen: list[str] = []

    _sub, gate_id = _seed_gate()
    fb_id = _steer(gate_id, "This is a QA activity, not research.")
    stub = _SeqProvider([_REVISED], default=_REVISED)
    service.rerun_with_steer(
        feedback_id=fb_id, provider_factory=make_factory(stub)
    )
    prompt = stub.calls[0]["messages"][0]["content"]
    seen.append(prompt)
    assert "This is a QA activity, not research." in prompt
    assert "ANALYST STEER" in prompt
    # The fence text is hard-wrapped, so normalise before matching.
    flat = " ".join(prompt.split())
    assert "may not be used as evidence" in flat
    assert "Re-evaluate the gate." in flat
    # The prior answer has to be in front of it, or "re-evaluate" has no
    # referent.
    assert "YOUR PRIOR OUTPUT" in prompt
    assert prompt.index("YOUR PRIOR OUTPUT") < prompt.index("ANALYST STEER")


# --- the flag and the implementation must not disagree ----------------------


def test_rerunnable_flags_match_the_adapters() -> None:
    """`rerunnable` is what the UI reads to decide whether to offer a steer.

    When it said True for a type with no adapter, the analyst got a checkbox
    that produced an error — the same shape of defect as a button that does
    nothing. This pins the flag to the implementation so the two cannot drift.
    """
    from feedback.registry import REGISTRY

    flagged = {et for et, spec in REGISTRY.items() if spec.rerunnable}
    implemented = set(service._STEER_ADAPTERS)
    assert flagged == implemented, (
        "every rerunnable element type needs an adapter in "
        "service._STEER_ADAPTERS, and vice versa"
    )
