"""Stage 3 triage API — run / state / decision endpoints (R4 Task 4).

TestClient against the real app (AUTH_ENABLED=False via conftest). The run
endpoint's background work is monkeypatched where only queuing matters; the
full-path integration test drives the real `run_triage` with a stubbed
provider, then exercises the decision endpoint end to end.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import get_args

import pytest
from fastapi.testclient import TestClient
from llm_stub import _SeqProvider, make_factory, seed_submission
from sqlalchemy import select

from api import triage as triage_api
from api.schemas import TriageClassificationOut
from api.stages import mark_intake_complete
from app import create_app
from db.models import (
    AuditEvent,
    DocumentKind,
    StageApplicability,
    StageName,
    Submission,
    SubmissionStage,
    TriageAction,
    TriageClassification,
)
from db.session import SessionLocal
from triage.document_requirements import REVIEW_TYPES, load_requirements
from triage.runner import run_triage
from triage.schemas import TriageResultPayload

_PROPOSED = "expedited_drug"

_VALID_PAYLOAD = json.dumps(
    {
        "review_type": _PROPOSED,
        "subpart_b": False,
        "subpart_c": False,
        "subpart_d": True,
        "evidence_excerpt": "Children aged 8-15 will receive the study drug.",
        "reasoning": "Minimal risk within a published expedited category.",
        "confidence": "high",
    }
)


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _seed(
    *,
    triage_applicable: bool = True,
    docs: list[tuple[DocumentKind, str, str]] | None = None,
) -> str:
    return seed_submission(
        docs if docs is not None else [],
        applicable_stage=StageName.TRIAGE if triage_applicable else None,
    )


def _fabricate_classification(submission_id: str) -> None:
    with SessionLocal() as s:
        s.add(
            TriageClassification(
                submission_id=submission_id,
                proposed_review_type=_PROPOSED,
                subpart_b=False,
                subpart_c=False,
                subpart_d=True,
                evidence_excerpt="Children aged 8-15 will receive the study drug.",
                reasoning="fabricated for test",
                confidence="high",
                prompt_version="v1",
            )
        )
        s.commit()


def _patch_run_triage(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the router's run_triage reference; return the call recorder."""
    calls: list[str] = []
    monkeypatch.setattr(triage_api, "run_triage", lambda sid: calls.append(sid))
    return calls


# ---------------------------------------------------------------------------
# POST .../triage/run
# ---------------------------------------------------------------------------


def test_run_queues_background_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _seed()
    calls = _patch_run_triage(monkeypatch)

    r = client.post(f"/api/submissions/{sub_id}/triage/run")
    assert r.status_code == 202, r.text
    assert r.json() == {"status": "queued"}
    assert calls == [sub_id]  # TestClient runs background tasks inline


def test_run_404_unknown_submission(client: TestClient) -> None:
    r = client.post("/api/submissions/does-not-exist/triage/run")
    assert r.status_code == 404


def test_run_409_when_triage_not_applicable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _seed(triage_applicable=False)  # jurisdictional incomplete
    calls = _patch_run_triage(monkeypatch)

    r = client.post(f"/api/submissions/{sub_id}/triage/run")
    assert r.status_code == 409
    assert "triage stage not applicable" in r.json()["detail"]
    assert calls == []


def test_run_409_when_short_circuited(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _seed(triage_applicable=False)
    with SessionLocal() as s:
        stage = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.TRIAGE.value,
            )
        ).one()
        stage.applicability = StageApplicability.NOT_APPLICABLE.value
        s.commit()
    calls = _patch_run_triage(monkeypatch)

    r = client.post(f"/api/submissions/{sub_id}/triage/run")
    assert r.status_code == 409
    assert "triage stage not applicable" in r.json()["detail"]
    assert calls == []


def test_run_409_when_already_confirmed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _seed()
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        sub.triage_confirmed_at = datetime.utcnow()
        s.commit()
    calls = _patch_run_triage(monkeypatch)

    r = client.post(f"/api/submissions/{sub_id}/triage/run")
    assert r.status_code == 409
    assert "triage already confirmed" in r.json()["detail"]
    assert calls == []


# ---------------------------------------------------------------------------
# GET .../triage
# ---------------------------------------------------------------------------


def test_get_state_empty_before_run(client: TestClient) -> None:
    sub_id = _seed()
    r = client.get(f"/api/submissions/{sub_id}/triage")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["submission_id"] == sub_id
    assert body["classification"] is None
    assert body["requirements"] is None
    assert body["stage_applicability"] == "applicable"
    assert body["stage_entered_at"] is None
    assert body["stage_completed_at"] is None
    assert body["confirmed"] is False


def test_get_state_404_unknown_submission(client: TestClient) -> None:
    r = client.get("/api/submissions/does-not-exist/triage")
    assert r.status_code == 404


def test_get_state_post_run_computes_requirements_from_proposed_type(
    client: TestClient,
) -> None:
    sub_id = _seed(
        docs=[
            (DocumentKind.COMPLETE_APPLICATION, "app.pdf", "application text"),
            (DocumentKind.PROTOCOL, "protocol.pdf", "protocol text"),
        ]
    )
    _fabricate_classification(sub_id)

    body = client.get(f"/api/submissions/{sub_id}/triage").json()
    assert body["classification"]["proposed_review_type"] == _PROPOSED
    assert body["classification"]["analyst_review_type"] is None
    req = body["requirements"]
    assert req["review_type"] == _PROPOSED  # no analyst type yet → proposed
    assert "complete_application" in req["satisfied"]
    assert "protocol" in req["satisfied"]
    matrix = load_requirements()[_PROPOSED]
    expected_missing_required = [
        k
        for k, v in matrix.items()
        if v == "Y" and k not in ("complete_application", "protocol")
    ]
    assert sorted(req["missing_required"]) == sorted(expected_missing_required)


def test_get_state_requirements_follow_analyst_review_type(
    client: TestClient,
) -> None:
    sub_id = _seed(docs=[(DocumentKind.COMPLETE_APPLICATION, "app.pdf", "x")])
    _fabricate_classification(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/triage/decision",
        json={
            "action": "modify",
            "review_type": "exempt",
            "reason_code": "local_policy",
        },
    )
    assert r.status_code == 200, r.text

    body = client.get(f"/api/submissions/{sub_id}/triage").json()
    assert body["requirements"]["review_type"] == "exempt"
    assert body["confirmed"] is True
    assert body["stage_completed_at"] is not None


# ---------------------------------------------------------------------------
# POST .../triage/decision
# ---------------------------------------------------------------------------


def test_decision_accept_happy_path_commits(client: TestClient) -> None:
    sub_id = _seed()
    _fabricate_classification(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/triage/decision",
        json={"action": "accept", "review_type": _PROPOSED},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["proposed_review_type"] == _PROPOSED
    assert body["analyst_review_type"] == _PROPOSED
    assert body["analyst_action"] == "accept"
    assert body["analyst_reason_code"] is None
    assert body["analyst_decided_at"] is not None

    # Committed: visible through a fresh DB session directly.
    with SessionLocal() as s:
        row = s.scalars(
            select(TriageClassification).where(
                TriageClassification.submission_id == sub_id
            )
        ).one()
        assert row.analyst_review_type == _PROPOSED
        assert row.analyst_user_id is not None  # users.id FK from AuthUser
        sub = s.get(Submission, sub_id)
        assert sub.triage_classification == _PROPOSED
        assert sub.triage_confirmed_at is not None
        review = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.REVIEW.value,
            )
        ).one()
        assert review.applicability == StageApplicability.APPLICABLE.value


def test_decision_not_run_404(client: TestClient) -> None:
    sub_id = _seed()  # stage rows but no classification

    r = client.post(
        f"/api/submissions/{sub_id}/triage/decision",
        json={"action": "accept", "review_type": _PROPOSED},
    )
    assert r.status_code == 404
    assert "has not been run" in r.json()["detail"]


def test_decision_already_confirmed_409(client: TestClient) -> None:
    sub_id = _seed()
    _fabricate_classification(sub_id)
    path = f"/api/submissions/{sub_id}/triage/decision"

    assert (
        client.post(path, json={"action": "accept", "review_type": _PROPOSED}).status_code
        == 200
    )
    r = client.post(
        path,
        json={
            "action": "modify",
            "review_type": "exempt",
            "reason_code": "local_policy",
        },
    )
    assert r.status_code == 409
    assert "immutable" in r.json()["detail"]


def test_decision_modify_without_reason_code_422(client: TestClient) -> None:
    sub_id = _seed()
    _fabricate_classification(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/triage/decision",
        json={"action": "modify", "review_type": "exempt"},
    )
    assert r.status_code == 422
    assert "reason_code is required" in r.json()["detail"]


def test_decision_accept_mismatched_review_type_422(client: TestClient) -> None:
    sub_id = _seed()
    _fabricate_classification(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/triage/decision",
        json={"action": "accept", "review_type": "exempt"},
    )
    assert r.status_code == 422
    assert "accept requires" in r.json()["detail"]


def test_decision_unknown_review_type_422(client: TestClient) -> None:
    sub_id = _seed()
    _fabricate_classification(sub_id)

    # Pydantic Literal validation rejects this before the domain layer.
    r = client.post(
        f"/api/submissions/{sub_id}/triage/decision",
        json={"action": "accept", "review_type": "full_board"},
    )
    assert r.status_code == 422


def test_decision_404_unknown_submission(client: TestClient) -> None:
    r = client.post(
        "/api/submissions/does-not-exist/triage/decision",
        json={"action": "accept", "review_type": _PROPOSED},
    )
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# SubmissionDetail enrichment
# ---------------------------------------------------------------------------


def test_submission_detail_includes_triage_block(client: TestClient) -> None:
    sub_id = _seed()
    body = client.get(f"/api/submissions/{sub_id}").json()
    assert body["triage"]["submission_id"] == sub_id
    assert body["triage"]["classification"] is None
    assert body["triage"]["confirmed"] is False

    _fabricate_classification(sub_id)
    body = client.get(f"/api/submissions/{sub_id}").json()
    assert body["triage"]["classification"]["proposed_review_type"] == _PROPOSED
    assert body["triage"]["requirements"]["review_type"] == _PROPOSED


# ---------------------------------------------------------------------------
# Full-path integration: real run_triage (stubbed provider) → API decision
# ---------------------------------------------------------------------------


def test_full_path_run_then_modify_activates_review(client: TestClient) -> None:
    sub_id = _seed(
        docs=[
            (DocumentKind.PROTOCOL, "protocol.pdf", "Children aged 8-15."),
            (DocumentKind.CONSENT, "consent.pdf", "You are invited."),
        ]
    )
    with SessionLocal() as s:
        mark_intake_complete(s, sub_id)
        s.commit()

    # Real runner, stubbed provider — same seam tests/triage use.
    stub = _SeqProvider(default=_VALID_PAYLOAD)
    run_triage(sub_id, provider_factory=make_factory(stub))

    state = client.get(f"/api/submissions/{sub_id}/triage").json()
    assert state["classification"]["proposed_review_type"] == _PROPOSED
    assert state["stage_entered_at"] is not None
    assert state["stage_completed_at"] is None
    assert state["confirmed"] is False

    r = client.post(
        f"/api/submissions/{sub_id}/triage/decision",
        json={
            "action": "modify",
            "review_type": "convened_drug",
            "reason_code": "evidence_insufficient",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["analyst_review_type"] == "convened_drug"

    detail = client.get(f"/api/submissions/{sub_id}").json()
    assert detail["triage"]["confirmed"] is True
    assert detail["triage"]["stage_completed_at"] is not None
    assert detail["triage"]["requirements"]["review_type"] == "convened_drug"
    review = next(
        s for s in detail["stages"] if s["stage_name"] == StageName.REVIEW.value
    )
    assert review["applicability"] == StageApplicability.APPLICABLE.value
    assert detail["current_stage"] == StageName.REVIEW.value

    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        assert sub.triage_classification == "convened_drug"
        dispositioned = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "signal.suggestion_dispositioned",
                AuditEvent.submission_id == sub_id,
            )
        ).all()
        assert len(dispositioned) == 1
        assert dispositioned[0].payload["action"] == "modify"
        assert dispositioned[0].payload["reason_code"] == "evidence_insufficient"


# ---------------------------------------------------------------------------
# Literal↔StrEnum pinning: schema Literals must stay in sync with the enums
# ---------------------------------------------------------------------------


def _literal_args(model: type, field_name: str) -> set[str]:
    """Extract the string values from a Pydantic model field's Literal type.

    Handles both bare ``Literal[...]`` and ``Literal[...] | None`` unions
    (same helper shape as tests/api/test_jurisdictional.py).
    """
    annotation = model.model_fields[field_name].annotation
    args = get_args(annotation)
    if not args:
        return set()
    nested = get_args(args[0])
    if nested:
        return set(nested)
    return set(args)


def test_triage_out_proposed_review_type_literals_match_review_types() -> None:
    assert _literal_args(TriageClassificationOut, "proposed_review_type") == set(
        REVIEW_TYPES
    )


def test_triage_out_analyst_review_type_literals_match_review_types() -> None:
    assert _literal_args(TriageClassificationOut, "analyst_review_type") == set(
        REVIEW_TYPES
    )


def test_triage_out_analyst_action_literals_match_triage_action_enum() -> None:
    assert _literal_args(TriageClassificationOut, "analyst_action") == {
        e.value for e in TriageAction
    }


def test_triage_decision_in_action_literals_match_triage_action_enum() -> None:
    assert _literal_args(triage_api.TriageDecisionIn, "action") == {
        e.value for e in TriageAction
    }


def test_triage_decision_in_review_type_literals_match_review_types() -> None:
    assert _literal_args(triage_api.TriageDecisionIn, "review_type") == set(
        REVIEW_TYPES
    )


def test_triage_out_confidence_literals_match_triage_result_payload() -> None:
    assert _literal_args(TriageClassificationOut, "confidence") == _literal_args(
        TriageResultPayload, "confidence"
    )
