"""Analyst corrections become pending candidates — de-identified on the way
in, refused when they cannot be, and never created when the loop is off.

The SME's 2026-09-14 ask: admins integrate *some* analyst corrections and see
"what was done". These tests are the "what was done" half: a ``modify``
disposition and an applied steer each queue exactly one candidate carrying
what the model said and what the analyst said instead.

The package conftest turns the loop ON. The "off" cases switch it off
explicitly, because the property is the difference.
"""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from llm_stub import _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from app import create_app
from db.models import (
    AuditEvent,
    CandidateStatus,
    DocumentKind,
    ElementType,
    ExampleCandidate,
    Finding,
    ReviewCheck,
    StageName,
    Submission,
)
from db.session import SessionLocal
from feedback import service as feedback_service
from learning import intake
from learning.intake import WITHHELD_TEXT, AnalystCorrection
from review.routing import checks_for
from review.runner import run_review
from settings.models import LearningSettings
from settings.store import SettingsGroup, set_group


def _payload(outcome: str = "pass", *, finding_text: str = "") -> str:
    return json.dumps(
        {
            "outcome": outcome,
            "finding_text": finding_text,
            "evidence_excerpt": "The protocol describes the study procedures.",
            "reasoning": "The criterion at the cited CFR section is satisfied.",
            "confidence": "high",
        }
    )


_PASS = _payload("pass")
_FAIL = _payload("fail_major", finding_text="No data monitoring plan is described.")
_DOCS = [
    (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
    (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
    (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
    (DocumentKind.HIPAA_AUTH, "hipaa.pdf", "HIPAA authorization."),
]
_CHECK = "data_monitoring"


@pytest.fixture(autouse=True)
def _gate_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The PHI gate clears text unchanged unless a test says otherwise.

    Patched at ``learning.promotion`` because that is the one gate; intake
    calls it rather than owning a second one.
    """
    _stub_gate(monkeypatch, needs_review=False)


def _stub_gate(monkeypatch: pytest.MonkeyPatch, *, needs_review: bool) -> None:
    class _V:
        presidio_spans: list = []
        llm_added_spans: list = []
        error_message = "a person's name survived Presidio" if needs_review else None

        def __init__(self, text: str) -> None:
            self.redacted_text = text
            self.needs_human_review = needs_review

    monkeypatch.setattr("learning.promotion.deidentify_text", lambda t: t)
    monkeypatch.setattr(
        "learning.promotion.verify_with_llm",
        lambda r, submission_id=None: _V(r),
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # The dev stub user is bootstrapped as an administrator, so the one test
    # that reaches the admin surface is refused on state, not on role.
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    return TestClient(create_app())


def _seed_with_failing_check() -> tuple[str, str]:
    """A submission where exactly ``_CHECK`` fails → one pending finding."""
    sub_id = seed_submission(_DOCS, applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        sub.triage_classification = "exempt"
        sub.triage_confirmed_at = datetime.utcnow()
        s.commit()
    responses = [_FAIL if c == _CHECK else _PASS for c in checks_for("exempt")]
    run_review(
        sub_id, provider_factory=make_factory(_SeqProvider(responses, default=_PASS))
    )
    with SessionLocal() as s:
        finding = s.scalars(
            select(Finding).where(Finding.submission_id == sub_id)
        ).one()
        return sub_id, finding.id


def _candidates() -> list[ExampleCandidate]:
    with SessionLocal() as s:
        rows = s.scalars(select(ExampleCandidate)).all()
        for r in rows:
            s.expunge(r)
        return rows


def _modify(client: TestClient, sub_id: str, finding_id: str, text: str) -> None:
    resp = client.post(
        f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition",
        json={"action": "modify", "reason_code": "analyst_judgment", "modified_text": text},
    )
    assert resp.status_code == 200, resp.text


# --- a modify disposition queues one candidate --------------------------------


def test_modify_creates_a_pending_candidate_when_on(client: TestClient) -> None:
    sub_id, finding_id = _seed_with_failing_check()
    _modify(client, sub_id, finding_id, "The DSMB charter on page 4 satisfies this.")

    rows = _candidates()
    assert len(rows) == 1
    c = rows[0]
    assert c.status == CandidateStatus.PENDING.value
    assert c.check_id == _CHECK
    assert c.element_type == ElementType.FINDING.value
    # What the model said, quoted; what the analyst changed it to, verbatim.
    assert "No data monitoring plan is described." in c.situation
    assert "fail_major" in c.situation
    assert c.correct_behavior == "The DSMB charter on page 4 satisfies this."
    # Cleared at intake, so the queue never holds un-redacted text.
    assert c.phi_gate_passed is True
    assert c.phi_gate_note and "at intake" in c.phi_gate_note


def test_modify_creates_nothing_when_off(client: TestClient) -> None:
    set_group(SettingsGroup.LEARNING, LearningSettings(enabled=False))
    sub_id, finding_id = _seed_with_failing_check()
    _modify(client, sub_id, finding_id, "The DSMB charter on page 4 satisfies this.")
    assert _candidates() == []
    # ...and the disposition itself still happened.
    with SessionLocal() as s:
        assert s.get(Finding, finding_id).status == "modified"


def test_accept_and_reject_create_nothing(client: TestClient) -> None:
    """Only a rewrite teaches something. Accepting agrees with the model and
    rejecting is a false positive the reason code already records."""
    sub_id, finding_id = _seed_with_failing_check()
    resp = client.post(
        f"/api/submissions/{sub_id}/review/findings/{finding_id}/disposition",
        json={"action": "reject", "reason_code": "false_positive"},
    )
    assert resp.status_code == 200
    assert _candidates() == []


def test_the_candidate_is_audited_with_its_source_and_no_prose(
    client: TestClient,
) -> None:
    sub_id, finding_id = _seed_with_failing_check()
    _modify(client, sub_id, finding_id, "The DSMB charter on page 4 satisfies this.")
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "learning.candidate_proposed"
            )
        ).all()
    assert len(events) == 1
    payload = events[0].payload
    assert payload["source"] == "disposition"
    assert payload["check_id"] == _CHECK
    assert "DSMB" not in json.dumps(payload)


def test_the_same_correction_twice_is_one_candidate(client: TestClient) -> None:
    """Reopen → re-modify to the same words is one correction, not two."""
    sub_id, finding_id = _seed_with_failing_check()
    _modify(client, sub_id, finding_id, "Same words.")
    client.post(
        f"/api/submissions/{sub_id}/review/findings/{finding_id}/reopen", json={}
    )
    _modify(client, sub_id, finding_id, "Same words.")
    assert len(_candidates()) == 1


# --- the PHI gate refuses un-redacted text ------------------------------------


def test_the_gate_refuses_text_it_cannot_clear(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A correction whose de-identification cannot be verified is recorded
    as refused: the row says it happened and why, and the words are not in
    it. The analyst's disposition is unaffected."""
    _stub_gate(monkeypatch, needs_review=True)
    sub_id, finding_id = _seed_with_failing_check()
    _modify(client, sub_id, finding_id, "Dr. Ada Lovelace's charter covers this.")

    rows = _candidates()
    assert len(rows) == 1
    c = rows[0]
    assert c.status == CandidateStatus.REJECTED.value
    assert c.phi_gate_passed is False
    assert c.situation == WITHHELD_TEXT
    assert c.correct_behavior == WITHHELD_TEXT
    assert c.phi_gate_note and "refused at intake" in c.phi_gate_note
    assert "could not be verified" in c.phi_gate_note

    with SessionLocal() as s:
        stored = [
            row.situation + row.correct_behavior
            for row in s.scalars(select(ExampleCandidate)).all()
        ]
        assert not any("Lovelace" in text for text in stored)
        assert s.get(Finding, finding_id).status == "modified"
        blocked = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "learning.candidate_phi_blocked"
            )
        ).all()
        assert len(blocked) == 1
        assert blocked[0].payload["source"] == "disposition"


def test_a_refused_candidate_cannot_be_approved(client: TestClient, monkeypatch) -> None:
    """Refused is terminal. There is no text to approve."""
    _stub_gate(monkeypatch, needs_review=True)
    sub_id, finding_id = _seed_with_failing_check()
    _modify(client, sub_id, finding_id, "anything")
    (c,) = _candidates()
    resp = client.post(f"/api/admin/learning/candidates/{c.id}/approve")
    assert resp.status_code == 409


def test_intake_failure_never_fails_the_disposition(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(**kwargs):
        raise RuntimeError("gateway down")

    monkeypatch.setattr("learning.intake.run_phi_gate", _boom)
    sub_id, finding_id = _seed_with_failing_check()
    _modify(client, sub_id, finding_id, "The DSMB charter on page 4 satisfies this.")
    with SessionLocal() as s:
        assert s.get(Finding, finding_id).status == "modified"
    assert _candidates() == []


# --- an applied steer queues one candidate ------------------------------------


def _steer_and_rerun(check_row_id: str, text: str) -> str:
    with SessionLocal() as s:
        fb = feedback_service.record_feedback(
            s,
            element_type=ElementType.REVIEW_CHECK,
            element_id=check_row_id,
            reason_codes=["false_positive"],
            feedback_text=text,
        )
        s.commit()
        fb_id = fb.id
    feedback_service.rerun_with_steer(
        feedback_id=fb_id,
        provider_factory=make_factory(_SeqProvider([_PASS], default=_PASS)),
    )
    return fb_id


def test_an_applied_steer_creates_a_candidate_from_the_prior_output() -> None:
    sub_id, _finding_id = _seed_with_failing_check()
    with SessionLocal() as s:
        check = s.scalars(
            select(ReviewCheck).where(
                ReviewCheck.submission_id == sub_id, ReviewCheck.check_id == _CHECK
            )
        ).one()
        check_row_id = check.id
    fb_id = _steer_and_rerun(check_row_id, "The DSMB charter is attached at appendix B.")

    rows = _candidates()
    assert len(rows) == 1
    c = rows[0]
    assert c.status == CandidateStatus.PENDING.value
    assert c.check_id == _CHECK
    assert c.source_feedback_id == fb_id
    assert c.kind == "false_positive"  # from the steer's reason code
    # The situation is what the model said BEFORE the steer, not after.
    assert "fail_major" in c.situation
    assert "No data monitoring plan is described." in c.situation
    assert c.correct_behavior == "The DSMB charter is attached at appendix B."
    with SessionLocal() as s:
        (event,) = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "learning.candidate_proposed"
            )
        ).all()
        assert event.payload["source"] == "steer"


def test_a_steer_creates_nothing_when_off() -> None:
    set_group(SettingsGroup.LEARNING, LearningSettings(enabled=False))
    sub_id, _ = _seed_with_failing_check()
    with SessionLocal() as s:
        check = s.scalars(
            select(ReviewCheck).where(
                ReviewCheck.submission_id == sub_id, ReviewCheck.check_id == _CHECK
            )
        ).one()
        check_row_id = check.id
    _steer_and_rerun(check_row_id, "The DSMB charter is attached at appendix B.")
    assert _candidates() == []


def test_a_steer_on_a_gate_creates_nothing() -> None:
    """Only review checks carry an examples slot; a candidate for a
    jurisdictional gate could never be published."""
    with SessionLocal() as s:
        correction = intake.correction_from_steer(
            s,
            type(
                "FB",
                (),
                {
                    "element_type": ElementType.JURISDICTIONAL_CHECK.value,
                    "element_id": "x",
                    "feedback_text": "reconsider",
                    "reason_codes": [],
                    "submission_id": "s",
                    "id": "f",
                },
            )(),
            {"result": "yes"},
        )
    assert correction is None


# --- the writer, directly ------------------------------------------------------


def test_propose_from_correction_returns_none_when_off() -> None:
    set_group(SettingsGroup.LEARNING, LearningSettings(enabled=False))
    correction = AnalystCorrection(
        source="disposition",
        check_id=_CHECK,
        element_type=ElementType.FINDING,
        kind=intake.CandidateKind.STYLE,
        model_said="The model said X.",
        analyst_said="The analyst said Y.",
        submission_id="s",
    )
    assert intake.propose_from_correction(correction) is None
    assert _candidates() == []


def test_the_situation_is_one_paragraph_so_the_render_holds_its_shape() -> None:
    text = intake.describe_model_output(
        check_id=_CHECK,
        outcome="fail_major",
        finding_text="Line one.\nLine two.",
        evidence_excerpt="quoted\ntext",
    )
    assert "\n" not in text
    assert "Adequate provision for monitoring data" in text
    assert 'Evidence quoted: "quoted text"' in text
