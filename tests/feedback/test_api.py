"""Feedback API — capture, rerun, history, capabilities."""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from llm_stub import _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from app import create_app
from db.models import (
    DocumentKind,
    ElementFeedback,
    Finding,
    FindingStatus,
    ReviewCheck,
    StageName,
    Submission,
)
from db.session import SessionLocal
from review.runner import run_review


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


PASS = _payload("pass")
FAIL_MAJOR = _payload("fail_major", finding_text="The criterion is not met.")

_DOCS = [
    (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "Full IRB application."),
    (DocumentKind.PROTOCOL, "protocol.pdf", "The protocol describes the study procedures."),
    (DocumentKind.CONSENT, "consent.pdf", "You are invited to participate."),
    (DocumentKind.HIPAA_AUTH, "hipaa.pdf", "HIPAA authorization."),
]


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _seed() -> tuple[str, str]:
    sub_id = seed_submission(_DOCS, applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        sub.triage_classification = "exempt"
        sub.triage_confirmed_at = datetime.utcnow()
        s.commit()
    run_review(sub_id, provider_factory=make_factory(_SeqProvider([FAIL_MAJOR], default=PASS)))
    with SessionLocal() as s:
        check = s.scalars(
            select(ReviewCheck).where(ReviewCheck.submission_id == sub_id)
        ).first()
        return sub_id, check.id


def _post(client: TestClient, sub_id: str, **body):
    return client.post(f"/api/submissions/{sub_id}/feedback", json=body)


# --- capture ----------------------------------------------------------------


def test_post_feedback_201(client: TestClient) -> None:
    sub_id, check_id = _seed()
    resp = _post(
        client,
        sub_id,
        element_type="review_check",
        element_id=check_id,
        reason_codes=["false_positive"],
        feedback_text="The DSMB charter is attached.",
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["round"] == 0
    assert body["reason_codes"] == ["false_positive"]
    assert body["steer_applied"] is False


def test_unknown_reason_code_is_422(client: TestClient) -> None:
    sub_id, check_id = _seed()
    resp = _post(
        client,
        sub_id,
        element_type="review_check",
        element_id=check_id,
        reason_codes=["invented"],
        feedback_text="x",
    )
    assert resp.status_code == 422


def test_unknown_element_is_404(client: TestClient) -> None:
    sub_id, _check = _seed()
    resp = _post(
        client,
        sub_id,
        element_type="review_check",
        element_id="nope",
        reason_codes=["duplicate"],
        feedback_text="x",
    )
    assert resp.status_code == 404


def test_unknown_submission_is_404(client: TestClient) -> None:
    _sub, check_id = _seed()
    resp = client.post(
        "/api/submissions/does-not-exist/feedback",
        json={
            "element_type": "review_check",
            "element_id": check_id,
            "reason_codes": ["duplicate"],
            "feedback_text": "x",
        },
    )
    assert resp.status_code == 404


def test_request_body_rejects_unknown_fields(client: TestClient) -> None:
    """extra="forbid" — the wire shape is closed, like every other decision in."""
    sub_id, check_id = _seed()
    resp = _post(
        client,
        sub_id,
        element_type="review_check",
        element_id=check_id,
        reason_codes=["duplicate"],
        feedback_text="x",
        sneaky_field="oops",
    )
    assert resp.status_code == 422


# --- rerun ------------------------------------------------------------------

_REVISED = json.dumps(
    {
        "outcome": "pass",
        "finding_text": "",
        "evidence_excerpt": "The protocol describes the study procedures.",
        "reasoning": "On re-reading, the criterion is satisfied.",
        "confidence": "medium",
    }
)


def test_rerun_endpoint_returns_the_new_revision(
    client: TestClient, monkeypatch
) -> None:
    import feedback.service as svc

    sub_id, check_id = _seed()
    resp = _post(
        client,
        sub_id,
        element_type="review_check",
        element_id=check_id,
        reason_codes=["false_positive"],
        feedback_text="The DSMB charter is attached.",
    )
    fb_id = resp.json()["id"]

    real = svc.rerun_with_steer
    monkeypatch.setattr(
        svc,
        "rerun_with_steer",
        lambda **kw: real(
            **kw,
            provider_factory=make_factory(_SeqProvider([_REVISED], default=_REVISED)),
        ),
    )
    import api.feedback as api_feedback

    monkeypatch.setattr(api_feedback.service, "rerun_with_steer", svc.rerun_with_steer)

    out = client.post(f"/api/submissions/{sub_id}/feedback/{fb_id}/rerun")
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["revision"] == 1
    assert body["payload"]["outcome"] == "pass"
    assert body["is_current"] is True
    assert body["steer_hash"]


def test_rerun_without_text_is_422(client: TestClient) -> None:
    sub_id, check_id = _seed()
    fb_id = _post(
        client,
        sub_id,
        element_type="review_check",
        element_id=check_id,
        reason_codes=["duplicate"],
    ).json()["id"]
    out = client.post(f"/api/submissions/{sub_id}/feedback/{fb_id}/rerun")
    assert out.status_code == 422


def test_rerun_on_a_locked_finding_is_409(client: TestClient) -> None:
    sub_id, check_id = _seed()
    with SessionLocal() as s:
        finding = s.scalars(select(Finding).where(Finding.submission_id == sub_id)).one()
        finding.status = FindingStatus.ACCEPTED.value
        s.commit()
    fb_id = _post(
        client,
        sub_id,
        element_type="review_check",
        element_id=check_id,
        reason_codes=["false_positive"],
        feedback_text="reconsider please",
    ).json()["id"]
    out = client.post(f"/api/submissions/{sub_id}/feedback/{fb_id}/rerun")
    assert out.status_code == 409


def test_failed_rerun_still_leaves_the_feedback_recorded(client: TestClient) -> None:
    """An analyst said something; a provider failure must not discard it."""
    sub_id, check_id = _seed()
    with SessionLocal() as s:
        finding = s.scalars(select(Finding).where(Finding.submission_id == sub_id)).one()
        finding.status = FindingStatus.REJECTED.value
        s.commit()

    resp = _post(
        client,
        sub_id,
        element_type="review_check",
        element_id=check_id,
        reason_codes=["false_positive"],
        feedback_text="please reconsider",
        request_rerun=True,
    )
    assert resp.status_code == 409
    with SessionLocal() as s:
        rows = s.scalars(select(ElementFeedback)).all()
    assert len(rows) == 1
    assert rows[0].feedback_text == "please reconsider"


# --- history ----------------------------------------------------------------


def test_history_reports_rerunnability_and_the_cap(client: TestClient) -> None:
    """The UI reads this instead of guessing, so button and server agree."""
    sub_id, check_id = _seed()
    resp = client.get(
        f"/api/submissions/{sub_id}/elements/review_check/{check_id}/history"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["rerunnable"] is True
    assert body["max_steer_rounds"] >= 1
    assert body["current_revision"] == 0
    assert body["revisions"] == []


def test_history_for_a_capture_only_type_reports_not_rerunnable(
    client: TestClient,
) -> None:
    from db.models import Determination

    sub_id, _check = _seed()
    with SessionLocal() as s:
        det = Determination(submission_id=sub_id, outcome="approved")
        s.add(det)
        s.commit()
        det_id = det.id
    resp = client.get(
        f"/api/submissions/{sub_id}/elements/determination/{det_id}/history"
    )
    assert resp.json()["rerunnable"] is False


def test_history_includes_recorded_feedback(client: TestClient) -> None:
    sub_id, check_id = _seed()
    _post(
        client,
        sub_id,
        element_type="review_check",
        element_id=check_id,
        reason_codes=["local_policy"],
        feedback_text="our office treats this differently",
    )
    body = client.get(
        f"/api/submissions/{sub_id}/elements/review_check/{check_id}/history"
    ).json()
    assert len(body["feedback"]) == 1
    assert body["feedback"][0]["reason_codes"] == ["local_policy"]


# --- capabilities -----------------------------------------------------------


def test_capabilities_reports_dictation_state(client: TestClient) -> None:
    resp = client.get("/api/feedback/capabilities")
    assert resp.status_code == 200
    body = resp.json()
    assert body["dictation_available"] is False
    assert body["reason"]


def test_transcribe_without_the_pack_is_422(client: TestClient) -> None:
    sub_id, _check = _seed()
    resp = client.post(
        f"/api/submissions/{sub_id}/feedback/transcribe",
        files={"audio": ("a.webm", b"fake", "audio/webm")},
    )
    assert resp.status_code == 422
