"""Stage 2 jurisdictional API — run / state / decision endpoints (R3 Task 5).

TestClient against the real app (AUTH_ENABLED=False via conftest). The run
endpoint's background work is monkeypatched where only queuing matters; the
full-path integration test drives the real `run_gates` with a stubbed
provider, then exercises the decision endpoint end to end.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import jurisdictional as juris_api
from api import studies as studies_module
from api.schemas import JurisdictionalCheckOut
from api.stages import mark_intake_complete
from app import create_app
from db.models import (
    AnalystAction,
    DeidStatus,
    Document,
    DocumentKind,
    GateName,
    GateResult,
    JurisdictionalCheck,
    StageApplicability,
    StageName,
    SubmissionStage,
)
from db.session import SessionLocal
from ingest.storage import write_deidentified
from jurisdictional.runner import GATE_ORDER, run_gates
from jurisdictional.schemas import GateResultPayload
from llm.providers.base import ProviderName, ProviderResult

_VALID_PAYLOAD = json.dumps(
    {
        "result": "yes",
        "evidence_excerpt": "We will conduct a systematic investigation.",
        "reasoning": "Both prongs of 45 CFR 46.102(l) are present.",
        "confidence": "high",
    }
)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(studies_module, "parse_and_deidentify", lambda doc_id: None)
    return TestClient(create_app())


def _create_submission(client: TestClient) -> str:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    assert cr.status_code == 201, cr.text
    return cr.json()["initial_submission_id"]


def _complete_intake(submission_id: str) -> None:
    with SessionLocal() as s:
        mark_intake_complete(s, submission_id)
        s.commit()


def _fabricate_checks(
    submission_id: str,
    results: dict[GateName, str] | None = None,
    *,
    analyst: dict[GateName, tuple[str, str]] | None = None,
) -> None:
    """Insert JurisdictionalCheck rows directly (no LLM), optionally with
    analyst decisions as {gate: (decision, action)}."""
    if results is None:
        results = {g: "yes" for g in GateName}
    analyst = analyst or {}
    with SessionLocal() as s:
        for gate, result in results.items():
            row = JurisdictionalCheck(
                submission_id=submission_id,
                gate=gate,
                result=result,
                evidence_excerpt="A systematic investigation.",
                reasoning="fabricated for test",
                confidence="high",
                citation_section_id="46.102(l)",
                prompt_version="v1",
            )
            if gate in analyst:
                decision, action = analyst[gate]
                row.analyst_decision = decision
                row.analyst_action = action
                row.analyst_decided_at = datetime.utcnow()
            s.add(row)
        s.commit()


def _patch_run_gates(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the router's run_gates reference; return the call recorder."""
    calls: list[str] = []
    monkeypatch.setattr(juris_api, "run_gates", lambda sid: calls.append(sid))
    return calls


# ---------------------------------------------------------------------------
# POST .../jurisdictional/run
# ---------------------------------------------------------------------------


def test_run_queues_background_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _create_submission(client)
    _complete_intake(sub_id)
    calls = _patch_run_gates(monkeypatch)

    r = client.post(f"/api/submissions/{sub_id}/jurisdictional/run")
    assert r.status_code == 202, r.text
    assert r.json() == {"status": "queued"}
    assert calls == [sub_id]  # TestClient runs background tasks inline


def test_run_404_unknown_submission(client: TestClient) -> None:
    r = client.post("/api/submissions/does-not-exist/jurisdictional/run")
    assert r.status_code == 404


def test_run_409_when_intake_incomplete(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _create_submission(client)
    calls = _patch_run_gates(monkeypatch)

    r = client.post(f"/api/submissions/{sub_id}/jurisdictional/run")
    assert r.status_code == 409
    assert r.json()["detail"] == "intake not complete"
    assert calls == []


def test_run_409_when_gate_terminally_decided(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _create_submission(client)
    _complete_intake(sub_id)
    _fabricate_checks(
        sub_id, analyst={GateName.IS_RESEARCH: ("yes", "accept")}
    )
    calls = _patch_run_gates(monkeypatch)

    r = client.post(f"/api/submissions/{sub_id}/jurisdictional/run")
    assert r.status_code == 409
    assert "terminal" in r.json()["detail"]
    assert "is_research" in r.json()["detail"]
    assert calls == []


def test_run_needs_review_decided_gate_does_not_block(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_id = _create_submission(client)
    _complete_intake(sub_id)
    _fabricate_checks(
        sub_id,
        analyst={GateName.IS_RESEARCH: ("needs_review", "needs_clarification")},
    )
    calls = _patch_run_gates(monkeypatch)

    r = client.post(f"/api/submissions/{sub_id}/jurisdictional/run")
    assert r.status_code == 202, r.text
    assert calls == [sub_id]


# ---------------------------------------------------------------------------
# GET .../jurisdictional
# ---------------------------------------------------------------------------


def test_get_state_empty_before_run(client: TestClient) -> None:
    sub_id = _create_submission(client)
    r = client.get(f"/api/submissions/{sub_id}/jurisdictional")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["submission_id"] == sub_id
    assert body["checks"] == []
    assert body["stage_applicability"] == "pending"
    assert body["stage_entered_at"] is None
    assert body["stage_completed_at"] is None
    assert body["short_circuited"] is False
    assert body["outcome_preview"] is None


def test_get_state_404_unknown_submission(client: TestClient) -> None:
    r = client.get("/api/submissions/does-not-exist/jurisdictional")
    assert r.status_code == 404


def test_get_state_checks_ordered_by_gate_order(client: TestClient) -> None:
    sub_id = _create_submission(client)
    # Insert in reverse order; the response must come back in GATE_ORDER.
    with SessionLocal() as s:
        for gate in reversed(GATE_ORDER):
            s.add(
                JurisdictionalCheck(
                    submission_id=sub_id, gate=gate, result="yes"
                )
            )
        s.commit()

    body = client.get(f"/api/submissions/{sub_id}/jurisdictional").json()
    assert [c["gate"] for c in body["checks"]] == [g.value for g in GATE_ORDER]
    first = body["checks"][0]
    assert first["result"] == "yes"
    assert first["analyst_decision"] is None
    assert first["created_at"] is not None


def test_outcome_preview_and_short_circuit_after_no_decision(
    client: TestClient,
) -> None:
    sub_id = _create_submission(client)
    _fabricate_checks(sub_id, {g: "yes" for g in GateName} | {GateName.HUMAN_SUBJECTS: "no"})

    r = client.post(
        f"/api/submissions/{sub_id}/jurisdictional/human_subjects/decision",
        json={"action": "accept", "decision": "no"},
    )
    assert r.status_code == 200, r.text

    body = client.get(f"/api/submissions/{sub_id}/jurisdictional").json()
    assert body["outcome_preview"] == "nhsr"
    assert body["short_circuited"] is True
    assert body["stage_completed_at"] is not None

    with SessionLocal() as s:
        triage = s.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == sub_id,
                SubmissionStage.stage_name == StageName.TRIAGE.value,
            )
        ).one()
        assert triage.applicability == StageApplicability.NOT_APPLICABLE.value


# ---------------------------------------------------------------------------
# POST .../jurisdictional/{gate}/decision
# ---------------------------------------------------------------------------


def test_decision_accept_happy_path_commits(client: TestClient) -> None:
    sub_id = _create_submission(client)
    _fabricate_checks(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/jurisdictional/is_research/decision",
        json={"action": "accept", "decision": "yes"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["gate"] == "is_research"
    assert body["result"] == "yes"
    assert body["analyst_decision"] == "yes"
    assert body["analyst_action"] == "accept"
    assert body["analyst_reason_code"] is None
    assert body["analyst_decided_at"] is not None

    # Committed: visible through a second request (fresh session).
    state = client.get(f"/api/submissions/{sub_id}/jurisdictional").json()
    decided = next(c for c in state["checks"] if c["gate"] == "is_research")
    assert decided["analyst_decision"] == "yes"

    # And via a fresh DB session directly.
    with SessionLocal() as s:
        row = s.scalars(
            select(JurisdictionalCheck).where(
                JurisdictionalCheck.submission_id == sub_id,
                JurisdictionalCheck.gate == GateName.IS_RESEARCH.value,
            )
        ).one()
        assert row.analyst_decision == "yes"
        assert row.analyst_user_id is not None  # users.id FK from AuthUser


def test_decision_override_without_reason_code_422(client: TestClient) -> None:
    sub_id = _create_submission(client)
    _fabricate_checks(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/jurisdictional/is_research/decision",
        json={"action": "override", "decision": "no"},
    )
    assert r.status_code == 422
    assert "reason_code is required" in r.json()["detail"]


def test_decision_bad_gate_name_422(client: TestClient) -> None:
    sub_id = _create_submission(client)
    _fabricate_checks(sub_id)

    r = client.post(
        f"/api/submissions/{sub_id}/jurisdictional/not_a_gate/decision",
        json={"action": "accept", "decision": "yes"},
    )
    assert r.status_code == 422


def test_decision_gate_not_run_404(client: TestClient) -> None:
    sub_id = _create_submission(client)  # stage rows but no checks

    r = client.post(
        f"/api/submissions/{sub_id}/jurisdictional/is_research/decision",
        json={"action": "accept", "decision": "yes"},
    )
    assert r.status_code == 404
    assert "has not been run" in r.json()["detail"]


def test_decision_redecide_terminal_409(client: TestClient) -> None:
    sub_id = _create_submission(client)
    _fabricate_checks(sub_id)
    path = f"/api/submissions/{sub_id}/jurisdictional/is_research/decision"

    assert client.post(path, json={"action": "accept", "decision": "yes"}).status_code == 200
    r = client.post(
        path,
        json={"action": "override", "decision": "no", "reason_code": "false_positive"},
    )
    assert r.status_code == 409
    assert "immutable" in r.json()["detail"]


def test_decision_redecide_needs_review_200(client: TestClient) -> None:
    sub_id = _create_submission(client)
    _fabricate_checks(sub_id)
    path = f"/api/submissions/{sub_id}/jurisdictional/human_subjects/decision"

    r1 = client.post(
        path,
        json={
            "action": "needs_clarification",
            "decision": "needs_review",
            "reason_code": "evidence_insufficient",
        },
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["analyst_decision"] == "needs_review"

    r2 = client.post(path, json={"action": "accept", "decision": "yes"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["analyst_decision"] == "yes"
    assert r2.json()["analyst_action"] == "accept"


# ---------------------------------------------------------------------------
# SubmissionDetail enrichment
# ---------------------------------------------------------------------------


def test_submission_detail_includes_jurisdictional_block(
    client: TestClient,
) -> None:
    sub_id = _create_submission(client)
    body = client.get(f"/api/submissions/{sub_id}").json()
    assert body["jurisdictional"]["submission_id"] == sub_id
    assert body["jurisdictional"]["checks"] == []
    assert body["jurisdictional"]["short_circuited"] is False

    _fabricate_checks(sub_id)
    body = client.get(f"/api/submissions/{sub_id}").json()
    assert [c["gate"] for c in body["jurisdictional"]["checks"]] == [
        g.value for g in GATE_ORDER
    ]


# ---------------------------------------------------------------------------
# Full-path integration: real run_gates (stubbed provider) → decide all yes
# ---------------------------------------------------------------------------


class _StubProvider:
    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult:
        return ProviderResult(text=_VALID_PAYLOAD, input_tokens=10, output_tokens=5)


def _attach_deidentified_document(submission_id: str) -> None:
    document_id = str(uuid.uuid4())
    locator = write_deidentified(
        submission_id,
        document_id,
        json.dumps(
            {
                "redacted_text": "A systematic investigation.",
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
                kind=DocumentKind.PROTOCOL,
                filename="protocol.pdf",
                original_path="unused",
                deidentified_path=locator,
                deid_status=DeidStatus.DONE,
            )
        )
        s.commit()


def test_full_path_run_then_decide_all_yes_activates_triage(
    client: TestClient,
) -> None:
    sub_id = _create_submission(client)
    _attach_deidentified_document(sub_id)
    _complete_intake(sub_id)

    # Real runner, stubbed provider — same seam tests/jurisdictional use.
    def _provider_factory(_name: ProviderName) -> _StubProvider:
        return _StubProvider()

    run_gates(sub_id, provider_factory=_provider_factory)

    state = client.get(f"/api/submissions/{sub_id}/jurisdictional").json()
    assert [c["gate"] for c in state["checks"]] == [g.value for g in GATE_ORDER]
    assert all(c["result"] == "yes" for c in state["checks"])
    assert state["stage_completed_at"] is None

    for gate in GATE_ORDER:
        r = client.post(
            f"/api/submissions/{sub_id}/jurisdictional/{gate.value}/decision",
            json={"action": "accept", "decision": "yes"},
        )
        assert r.status_code == 200, r.text

    detail = client.get(f"/api/submissions/{sub_id}").json()
    assert detail["jurisdictional"]["stage_completed_at"] is not None
    assert detail["jurisdictional"]["short_circuited"] is False
    triage = next(
        s for s in detail["stages"] if s["stage_name"] == StageName.TRIAGE.value
    )
    assert triage["applicability"] == StageApplicability.APPLICABLE.value
    assert detail["current_stage"] == StageName.TRIAGE.value


# ---------------------------------------------------------------------------
# Literal↔StrEnum pinning: schema Literals must stay in sync with the enums
# ---------------------------------------------------------------------------


def _literal_args(model: type, field_name: str) -> set[str]:
    """Extract the string values from a Pydantic model field's Literal type.

    Handles both bare ``Literal[...]`` and ``Literal[...] | None`` unions
    by unwrapping ``get_args`` recursively until we hit the Literal level.
    """
    annotation = model.model_fields[field_name].annotation
    # Unwrap Union / Optional — get_args on a bare Literal returns its values
    # directly; get_args on ``X | None`` returns (X, NoneType).
    args = get_args(annotation)
    if not args:
        # No type arguments — annotation *is* the Literal (shouldn't happen
        # for the fields we care about, but be defensive).
        return set()
    # If the first arg is itself a Literal-flavoured type, recurse one level.
    # e.g. ``Literal["yes", "no"] | None`` → args == (Literal["yes","no"], NoneType)
    nested = get_args(args[0])
    if nested:
        return set(nested)
    # Bare Literal — args are the string values themselves.
    return set(args)


def test_jurisdictional_check_out_gate_literals_match_gate_name_enum() -> None:
    """JurisdictionalCheckOut.gate Literal values == {e.value for e in GateName}."""
    assert _literal_args(JurisdictionalCheckOut, "gate") == {
        e.value for e in GateName
    }


def test_jurisdictional_check_out_result_literals_match_gate_result_enum() -> None:
    """JurisdictionalCheckOut.result Literal values == {e.value for e in GateResult}."""
    assert _literal_args(JurisdictionalCheckOut, "result") == {
        e.value for e in GateResult
    }


def test_jurisdictional_check_out_analyst_decision_literals_match_gate_result_enum() -> None:
    """JurisdictionalCheckOut.analyst_decision Literal values == GateResult values."""
    assert _literal_args(JurisdictionalCheckOut, "analyst_decision") == {
        e.value for e in GateResult
    }


def test_jurisdictional_check_out_analyst_action_literals_match_analyst_action_enum() -> None:
    """JurisdictionalCheckOut.analyst_action Literal values == {e.value for e in AnalystAction}."""
    assert _literal_args(JurisdictionalCheckOut, "analyst_action") == {
        e.value for e in AnalystAction
    }


def test_jurisdictional_check_out_confidence_literals_match_gate_result_payload() -> None:
    """JurisdictionalCheckOut.confidence Literal values == GateResultPayload.confidence values.

    GateResultPayload is the schema source for confidence levels — both models
    must define the same set so the runner's output maps cleanly to the wire format.
    """
    assert _literal_args(JurisdictionalCheckOut, "confidence") == _literal_args(
        GateResultPayload, "confidence"
    )


# ---------------------------------------------------------------------------
# Progress reporting + the double-POST race
# ---------------------------------------------------------------------------


def test_state_reports_no_run_in_flight_by_default(client: TestClient) -> None:
    sub_id = _create_submission(client)
    body = client.get(f"/api/submissions/{sub_id}/jurisdictional").json()
    assert body["running"] is False
    assert body["current_step"] is None
    assert body["gates_expected"] == len(GATE_ORDER)


def test_state_reports_a_live_run_and_the_gate_in_flight(
    client: TestClient,
) -> None:
    import run_progress

    sub_id = _create_submission(client)
    run_progress.begin("jurisdictional", sub_id)
    run_progress.step("jurisdictional", sub_id, "human_subjects")

    body = client.get(f"/api/submissions/{sub_id}/jurisdictional").json()
    assert body["running"] is True
    assert body["current_step"] == "human_subjects"
    assert body["gates_done"] == 0


def test_a_second_run_while_one_is_in_flight_is_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The documented double-POST race — two clicks, two full gate runs."""
    sub_id = _create_submission(client)
    _complete_intake(sub_id)
    calls = _patch_run_gates(monkeypatch)

    first = client.post(f"/api/submissions/{sub_id}/jurisdictional/run")
    assert first.status_code == 202, first.text

    second = client.post(f"/api/submissions/{sub_id}/jurisdictional/run")
    assert second.status_code == 409, second.text
    assert calls == [sub_id], "the second POST must not queue a second run"


def test_run_gates_releases_the_claim_even_when_a_gate_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercises the real wrapper, not a stand-in.

    `run_gates` raises `GateRunnerError` after attempting every gate. If the
    claim survived that, a transient provider failure would lock the
    submission out of ever being re-run.
    """
    import run_progress
    from jurisdictional import runner as juris_runner

    sub_id = "submission-under-test"
    run_progress.begin("jurisdictional", sub_id)
    monkeypatch.setattr(
        juris_runner,
        "_run_gates",
        lambda sid, **kw: (_ for _ in ()).throw(RuntimeError("boom")),
    )

    with pytest.raises(RuntimeError):
        juris_runner.run_gates(sub_id)

    assert run_progress.is_running("jurisdictional", sub_id) is False
