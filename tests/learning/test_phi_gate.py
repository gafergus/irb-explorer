"""The PHI gate — the single boundary this whole feature turns on.

Promotion is the one place where prose written about ONE submission enters
EVERY future prompt for a check. If the gate leaks, an identifier written in
haste about one study is shown to the model on every review from then on.

These tests stub the de-identification pipeline rather than exercising
Presidio's accuracy: what is under test is that the gate is *wired* — that a
flagged result blocks, that the stored text is the redacted text, and that a
set cannot be published around it.
"""

from __future__ import annotations

import pytest

from db.models import (
    CandidateKind,
    CandidateStatus,
    ElementType,
    ExampleCandidate,
)
from db.session import SessionLocal
from learning import candidates as candidates_mod
from learning import sets as sets_mod
from learning.promotion import PHIGateBlocked, run_phi_gate


class _Span:
    def model_dump(self):  # pragma: no cover - shape only
        return {}


class _Verification:
    def __init__(self, redacted: str, *, needs_review: bool = False, added: int = 0):
        self.redacted_text = redacted
        self.presidio_spans = [_Span()]
        self.llm_added_spans = [_Span()] * added
        self.needs_human_review = needs_review
        self.error_message = "unverifiable span" if needs_review else None
        self.llm_call_ids = []


def _stub_pipeline(monkeypatch, *, redacted: str, needs_review: bool = False):
    """Replace both de-identification stages with a predictable stub."""
    monkeypatch.setattr(
        "learning.promotion.deidentify_text", lambda text: text, raising=True
    )
    monkeypatch.setattr(
        "learning.promotion.verify_with_llm",
        lambda result, submission_id=None: _Verification(
            redacted, needs_review=needs_review
        ),
        raising=True,
    )


# --- the gate itself ---------------------------------------------------------


def test_gate_returns_the_redacted_text_not_the_input(monkeypatch) -> None:
    _stub_pipeline(monkeypatch, redacted="[REDACTED] was enrolled early.")
    result = run_phi_gate(
        situation="Dr Hartley's patient was enrolled early.",
        correct_behavior="Flag the deviation.",
    )
    assert "Hartley" not in result.situation
    assert result.situation == "[REDACTED] was enrolled early."


def test_gate_blocks_when_de_identification_needs_human_review(monkeypatch) -> None:
    """A maybe is a no. This is the property the feature rests on."""
    _stub_pipeline(monkeypatch, redacted="whatever", needs_review=True)
    with pytest.raises(PHIGateBlocked, match="will not be promoted"):
        run_phi_gate(situation="something", correct_behavior="something else")


def test_gate_refuses_half_an_example(monkeypatch) -> None:
    _stub_pipeline(monkeypatch, redacted="x")
    with pytest.raises(PHIGateBlocked):
        run_phi_gate(situation="only this", correct_behavior="   ")


def test_gate_checks_both_fields(monkeypatch) -> None:
    """correct_behavior is injected into prompts too, and is just as likely to
    quote the protocol as situation is."""
    calls: list[str] = []

    def _verify(result, submission_id=None):
        calls.append("called")
        return _Verification("clean", needs_review=len(calls) == 2)

    monkeypatch.setattr("learning.promotion.deidentify_text", lambda t: t)
    monkeypatch.setattr("learning.promotion.verify_with_llm", _verify)
    with pytest.raises(PHIGateBlocked, match="correct_behavior"):
        run_phi_gate(situation="a", correct_behavior="b")


# --- the gate as wired into approval ----------------------------------------


def _make_candidate(session, **kw) -> ExampleCandidate:
    return candidates_mod.create_candidate(
        session,
        element_type=ElementType.REVIEW_CHECK,
        kind=CandidateKind.FALSE_POSITIVE,
        situation=kw.get("situation", "A study with an attached DSMB charter."),
        correct_behavior=kw.get("correct_behavior", "Pass the monitoring check."),
        check_id=kw.get("check_id", "data_monitoring"),
    )


def test_approval_replaces_the_stored_text_with_the_redacted_text(
    monkeypatch,
) -> None:
    """What the analyst typed is NOT what gets promoted."""
    _stub_pipeline(monkeypatch, redacted="[REDACTED] charter attached.")
    with SessionLocal() as s:
        candidate = _make_candidate(
            s, situation="Dr Hartley confirmed the charter is attached."
        )
        s.commit()
        candidates_mod.approve_candidate(s, candidate_id=candidate.id)
        s.commit()
        s.refresh(candidate)
        assert "Hartley" not in candidate.situation
        assert candidate.phi_gate_passed is True
        assert candidate.status == CandidateStatus.APPROVED.value


def test_blocked_approval_leaves_the_candidate_pending_and_says_why(
    monkeypatch,
) -> None:
    """It must be fixable: the reviewer rewrites and re-submits."""
    _stub_pipeline(monkeypatch, redacted="x", needs_review=True)
    with SessionLocal() as s:
        candidate = _make_candidate(s)
        s.commit()
        with pytest.raises(PHIGateBlocked):
            candidates_mod.approve_candidate(s, candidate_id=candidate.id)
        s.commit()
        s.refresh(candidate)
        assert candidate.status == CandidateStatus.PENDING.value
        assert candidate.phi_gate_passed is False
        assert candidate.phi_gate_note


def test_a_blocked_approval_is_audit_logged(monkeypatch) -> None:
    """An approval that did NOT happen because of PHI is exactly what an
    auditor should be able to see."""
    from sqlalchemy import select

    from db.models import AuditEvent

    _stub_pipeline(monkeypatch, redacted="x", needs_review=True)
    with SessionLocal() as s:
        candidate = _make_candidate(s)
        s.commit()
        with pytest.raises(PHIGateBlocked):
            candidates_mod.approve_candidate(s, candidate_id=candidate.id)
        s.commit()
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "learning.candidate_phi_blocked"
            )
        ).all()
    assert len(events) == 1
    assert "situation" not in str(events[0].payload)


# --- the gate cannot be routed around ---------------------------------------


def test_publishing_refuses_a_candidate_that_never_passed_the_gate() -> None:
    """Second, independent check. Approval sets both flags together, so this is
    unreachable through the API — which is why it is worth asserting."""
    with SessionLocal() as s:
        candidate = _make_candidate(s)
        candidate.status = CandidateStatus.APPROVED.value
        candidate.phi_gate_passed = False  # forced
        s.commit()
        with pytest.raises(sets_mod.ExampleSetError, match="PHI gate"):
            sets_mod.publish_example_set(
                s, check_id="data_monitoring", candidate_ids=[candidate.id]
            )


def test_publishing_refuses_a_pending_candidate() -> None:
    with SessionLocal() as s:
        candidate = _make_candidate(s)
        s.commit()
        with pytest.raises(sets_mod.ExampleSetError, match="not approved"):
            sets_mod.publish_example_set(
                s, check_id="data_monitoring", candidate_ids=[candidate.id]
            )


def test_publishing_refuses_a_candidate_from_another_check() -> None:
    """An example about consent must not calibrate the monitoring check."""
    with SessionLocal() as s:
        candidate = _make_candidate(s, check_id="informed_consent")
        candidate.status = CandidateStatus.APPROVED.value
        candidate.phi_gate_passed = True
        s.commit()
        with pytest.raises(sets_mod.ExampleSetError, match="belongs to check"):
            sets_mod.publish_example_set(
                s, check_id="data_monitoring", candidate_ids=[candidate.id]
            )


def test_rejection_runs_no_gate_because_the_text_goes_nowhere() -> None:
    with SessionLocal() as s:
        candidate = _make_candidate(s)
        s.commit()
        candidates_mod.reject_candidate(
            s, candidate_id=candidate.id, reason_code="false_positive"
        )
        s.commit()
        s.refresh(candidate)
        assert candidate.status == CandidateStatus.REJECTED.value
        assert candidate.phi_gate_passed is False


def test_review_decisions_are_immutable() -> None:
    with SessionLocal() as s:
        candidate = _make_candidate(s)
        s.commit()
        candidates_mod.reject_candidate(
            s, candidate_id=candidate.id, reason_code="duplicate"
        )
        s.commit()
        with pytest.raises(candidates_mod.CandidateAlreadyReviewedError):
            candidates_mod.reject_candidate(
                s, candidate_id=candidate.id, reason_code="duplicate"
            )
