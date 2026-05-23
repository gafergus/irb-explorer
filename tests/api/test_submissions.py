"""Shape tests for the JSON API. Pipeline is stubbed so tests don't burn
quota or hit Docling — pipeline behavior itself is covered by
tests/parsing and tests/deidentify."""

from __future__ import annotations

from io import BytesIO

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # Replace the background task with a no-op so create_submission_route
    # returns immediately without launching Docling/Anthropic.
    import api.submissions as submissions_module

    def _noop(_document_id: str) -> None:  # pragma: no cover — intentionally empty
        return

    monkeypatch.setattr(submissions_module, "parse_and_deidentify", _noop)

    from app import create_app

    return TestClient(create_app())


def _upload(client: TestClient, *, filename: str = "tiny.pdf", kind: str = "protocol"):
    files = {"file": (filename, BytesIO(b"not-a-real-pdf"), "application/pdf")}
    data = {"kind": kind}
    return client.post("/api/submissions", files=files, data=data)


def test_create_submission_returns_201_and_summary(client: TestClient) -> None:
    r = _upload(client)
    assert r.status_code == 201
    body = r.json()
    assert body["id"]
    assert body["status"] == "uploaded"
    # Newly created submissions are working in the intake stage.
    assert body["current_stage"] == "intake"
    assert body["created_at"]


def test_create_submission_rejects_empty_upload(client: TestClient) -> None:
    files = {"file": ("empty.pdf", BytesIO(b""), "application/pdf")}
    r = client.post("/api/submissions", files=files, data={"kind": "protocol"})
    assert r.status_code == 400
    assert "empty" in r.json()["detail"].lower()


def test_create_submission_rejects_invalid_kind(client: TestClient) -> None:
    files = {"file": ("x.pdf", BytesIO(b"xx"), "application/pdf")}
    r = client.post("/api/submissions", files=files, data={"kind": "garbage"})
    assert r.status_code == 400
    assert "invalid kind" in r.json()["detail"].lower()


def test_list_submissions_newest_first(client: TestClient) -> None:
    ids = [_upload(client, filename=f"a-{i}.pdf").json()["id"] for i in range(3)]
    r = client.get("/api/submissions")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 3
    # Newest first
    assert [b["id"] for b in body] == list(reversed(ids))
    for s in body:
        assert s["document_count"] == 1
        assert s["current_stage"] == "intake"


def test_get_submission_detail_includes_six_stages(client: TestClient) -> None:
    sid = _upload(client).json()["id"]
    r = client.get(f"/api/submissions/{sid}")
    assert r.status_code == 200
    body = r.json()

    # All six stages present, intake applicable, others pending.
    stage_names = [s["stage_name"] for s in body["stages"]]
    assert stage_names == [
        "intake",
        "jurisdictional",
        "triage",
        "review",
        "determination",
        "post_approval",
    ]
    intake = body["stages"][0]
    assert intake["applicability"] == "applicable"
    assert intake["entered_at"] is not None
    assert intake["completed_at"] is None
    assert all(s["applicability"] == "pending" for s in body["stages"][1:])

    # One document, no-op pipeline left it in initial state.
    assert len(body["documents"]) == 1
    doc = body["documents"][0]
    assert doc["kind"] == "protocol"
    assert doc["parse_status"] == "pending"
    assert doc["deid_status"] == "pending"


def test_get_submission_404(client: TestClient) -> None:
    r = client.get("/api/submissions/does-not-exist")
    assert r.status_code == 404


def test_intake_completes_and_advances_current_stage(client: TestClient) -> None:
    """When pipeline finishes (or we simulate it), intake.completed_at is
    set and current_stage advances to jurisdictional."""
    sid = _upload(client).json()["id"]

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


def test_openapi_schema_lists_api_routes(client: TestClient) -> None:
    """Frontend type generation depends on this — guard it explicitly."""
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/api/submissions" in paths
    assert "/api/submissions/{submission_id}" in paths
    assert "post" in paths["/api/submissions"]
    assert "get" in paths["/api/submissions"]
    assert "get" in paths["/api/submissions/{submission_id}"]
