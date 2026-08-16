"""Pressing a disposition button once must not trap the submission.

Two defects, reported together and fixed together.

**Dispositions were permanent.** accept / modify / reject raised
`FindingAlreadyDecidedError` forever after. That is a defensible
record-keeping stance and an indefensible interface: a mis-click could not be
undone.

**`needs_pi_clarification` was worse — it was a dead end.** It left the
check unresolved, so the review never completed and the determination stage
never opened, while offering nowhere to write the question and no way to send
it. The only escape was to re-disposition as though clarification had never
been needed.

What immutability was actually protecting is preserved: nothing is erased.
The original disposition event stays in the trail, reopening adds
`review.finding_reopened` naming what it undid, and a re-disposition adds its
own. accept → reopen → reject reads as three deliberate acts.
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
    DocumentKind,
    Finding,
    FindingStatus,
    StageName,
    Submission,
)
from db.session import SessionLocal
from review.routing import checks_for
from review.runner import run_review

REVIEW_TYPE = "convened_other"


def _payload(outcome: str, text: str = "") -> str:
    return json.dumps({
        "outcome": outcome, "finding_text": text,
        "evidence_excerpt": "Subjects will undergo a blood draw.",
        "reasoning": "The criterion is not satisfied.", "confidence": "high",
    })


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _seed_with_finding() -> tuple[str, str]:
    docs = [
        (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Application."),
        (DocumentKind.PROTOCOL, "p.pdf", "The protocol describes the procedures."),
        (DocumentKind.CONSENT, "c.pdf", "You are invited."),
        (DocumentKind.HIPAA_AUTH, "h.pdf", "HIPAA."),
    ]
    sub_id = seed_submission(docs, applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        sub.triage_classification = REVIEW_TYPE
        sub.triage_confirmed_at = datetime.utcnow()
        s.commit()
    route = checks_for(REVIEW_TYPE)
    responses = [_payload("fail_major", "The consent form omits the blood draw risks.")]
    responses += [_payload("pass")] * (len(route) - 1)
    run_review(sub_id, provider_factory=make_factory(_SeqProvider(responses, default=_payload("pass"))))
    with SessionLocal() as s:
        fid = s.scalars(select(Finding).where(Finding.submission_id == sub_id)).one().id
    return sub_id, fid


def _dispose(client, sub, fid, **body):
    return client.post(
        f"/api/submissions/{sub}/review/findings/{fid}/disposition", json=body
    )


# --- clarification is no longer a dead end -----------------------------------


def test_clarification_requires_the_question(client: TestClient) -> None:
    """Requiring the text is what turns the status from a trap into a step."""
    sub, fid = _seed_with_finding()
    r = _dispose(client, sub, fid, action="needs_clarification", reason_code="analyst_judgment")
    assert r.status_code == 422
    assert "clarification_request is required" in r.json()["detail"]


def test_clarification_is_recorded_and_returned(client: TestClient) -> None:
    sub, fid = _seed_with_finding()
    question = "Which team members will obtain consent, and where?"
    r = _dispose(
        client, sub, fid,
        action="needs_clarification", reason_code="analyst_judgment",
        clarification_request=question,
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "needs_pi_clarification"
    assert r.json()["clarification_request"] == question


def test_clarification_text_is_rejected_on_other_actions(client: TestClient) -> None:
    sub, fid = _seed_with_finding()
    r = _dispose(client, sub, fid, action="accept", clarification_request="why?")
    assert r.status_code == 422


# --- a disposition can be undone ---------------------------------------------


@pytest.mark.parametrize("action", ["accept", "reject"])
def test_a_terminal_disposition_can_be_reopened(client: TestClient, action: str) -> None:
    """The core complaint: press once and you are stuck."""
    sub, fid = _seed_with_finding()
    assert _dispose(client, sub, fid, action=action, reason_code="analyst_judgment").status_code == 200
    # Previously this was the end of the road.
    assert _dispose(client, sub, fid, action="accept", reason_code="analyst_judgment").status_code == 409

    r = client.post(f"/api/submissions/{sub}/review/findings/{fid}/reopen", json={})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending"

    # ...and it can now be dispositioned differently.
    assert _dispose(client, sub, fid, action="reject", reason_code="analyst_judgment").status_code == 200


def test_reopening_clears_the_analyst_decision_fields(client: TestClient) -> None:
    sub, fid = _seed_with_finding()
    _dispose(client, sub, fid, action="accept", reason_code="analyst_judgment")
    client.post(f"/api/submissions/{sub}/review/findings/{fid}/reopen", json={})
    with SessionLocal() as s:
        f = s.get(Finding, fid)
        assert f.status == FindingStatus.PENDING.value
        assert f.analyst_reason_code is None
        assert f.analyst_decided_at is None


def test_reopening_keeps_the_analysts_own_words(client: TestClient) -> None:
    """Reopening to adjust wording should not make you retype it."""
    sub, fid = _seed_with_finding()
    _dispose(
        client, sub, fid, action="modify",
        reason_code="analyst_judgment", modified_text="The consent form omits X.",
    )
    client.post(f"/api/submissions/{sub}/review/findings/{fid}/reopen", json={})
    with SessionLocal() as s:
        assert s.get(Finding, fid).modified_text == "The consent form omits X."


def test_reopen_is_idempotent(client: TestClient) -> None:
    sub, fid = _seed_with_finding()
    a = client.post(f"/api/submissions/{sub}/review/findings/{fid}/reopen", json={})
    b = client.post(f"/api/submissions/{sub}/review/findings/{fid}/reopen", json={})
    assert a.status_code == b.status_code == 200


def test_reopening_an_unknown_finding_is_404(client: TestClient) -> None:
    sub, _ = _seed_with_finding()
    r = client.post(f"/api/submissions/{sub}/review/findings/nope/reopen", json={})
    assert r.status_code == 404


# --- the record gains a step rather than losing one --------------------------


def test_the_whole_sequence_is_in_the_audit_trail(client: TestClient) -> None:
    """What immutability was protecting: the record must not rewrite itself."""
    sub, fid = _seed_with_finding()
    _dispose(client, sub, fid, action="accept", reason_code="analyst_judgment")
    client.post(
        f"/api/submissions/{sub}/review/findings/{fid}/reopen",
        json={"reason": "clicked the wrong button"},
    )
    _dispose(client, sub, fid, action="reject", reason_code="analyst_judgment")

    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent)
            .where(AuditEvent.submission_id == sub)
            .where(AuditEvent.event_type.in_(
                ["review.finding_dispositioned", "review.finding_reopened"]
            ))
            .order_by(AuditEvent.seq)
        ).all()
    kinds = [e.event_type for e in events]
    assert kinds == [
        "review.finding_dispositioned",
        "review.finding_reopened",
        "review.finding_dispositioned",
    ], f"the trail should read as three deliberate acts, got {kinds}"

    reopened = events[1]
    assert reopened.payload["previous_status"] == "accepted"
    assert reopened.payload["reason"] == "clicked the wrong button"
