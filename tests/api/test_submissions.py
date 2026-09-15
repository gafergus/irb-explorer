"""Shape tests for GET /api/submissions/:id (read-only stage-panel path).

POST /api/submissions and GET /api/submissions (list) were removed in v0.3.
Creation now goes through POST /api/studies.
Full compat assertions are in test_submission_compat.py.

# TODO: restore upload-flow integration coverage (test_intake_completes_*
#       and full six-stage smoke) as a study-flow integration test once
#       POST /api/studies/:id/submit is wired up end-to-end (Task 15+).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import studies as studies_module
from app import create_app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(studies_module, "parse_and_deidentify", lambda doc_id: None)
    return TestClient(create_app())


def test_get_submission_detail_includes_five_stages(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    assert cr.status_code == 201, cr.text
    sub_id = cr.json()["initial_submission_id"]

    r = client.get(f"/api/submissions/{sub_id}")
    assert r.status_code == 200
    body = r.json()

    # All five stages present, intake applicable, others pending. Five since
    # 2026-09-14 (decision D2): post-approval is not a stage of this product.
    stage_names = [s["stage_name"] for s in body["stages"]]
    assert stage_names == [
        "intake",
        "jurisdictional",
        "triage",
        "review",
        "determination",
    ]
    intake = body["stages"][0]
    assert intake["applicability"] == "applicable"
    assert intake["entered_at"] is not None
    assert intake["completed_at"] is None
    assert all(s["applicability"] == "pending" for s in body["stages"][1:])


def test_get_submission_404(client: TestClient) -> None:
    r = client.get("/api/submissions/does-not-exist")
    assert r.status_code == 404


def test_intake_completes_and_advances_current_stage(client: TestClient) -> None:
    """When pipeline finishes (or we simulate it), intake.completed_at is
    set and current_stage advances to jurisdictional."""
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    assert cr.status_code == 201, cr.text
    sid = cr.json()["initial_submission_id"]

    # Simulate the pipeline finishing the intake stage.
    from api.stages import mark_intake_complete
    from db.session import SessionLocal

    with SessionLocal() as session:
        mark_intake_complete(session, sid)
        session.commit()

    body = client.get(f"/api/submissions/{sid}").json()
    intake = body["stages"][0]
    assert intake["completed_at"] is not None
    # With intake done and jurisdictional pending, current_stage advances.
    assert body["current_stage"] == "jurisdictional"
