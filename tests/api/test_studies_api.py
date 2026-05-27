"""Tests for /api/studies endpoints."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import studies as studies_module
from app import create_app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # Replace the background task with a no-op so attach_document_to_study
    # returns immediately without launching Docling/Presidio.
    monkeypatch.setattr(studies_module, "parse_and_deidentify", lambda doc_id: None)
    return TestClient(create_app())


def test_create_study_returns_201_with_initial_submission_id(client: TestClient) -> None:
    r = client.post(
        "/api/studies",
        json={"title": "Test Study", "pi_name": "Dr. Test", "description": "tiny"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["title"] == "Test Study"
    assert body["pi_name"] == "Dr. Test"
    assert body["description"] == "tiny"
    assert body["status"] == "draft"
    assert body["initial_submission_id"]
    assert body["id"]


def test_create_study_rejects_empty_title(client: TestClient) -> None:
    r = client.post("/api/studies", json={"title": "", "pi_name": "p"})
    assert r.status_code == 422


def test_create_study_writes_audit_event(client: TestClient) -> None:
    from sqlalchemy import select

    from db.models import AuditEvent
    from db.session import SessionLocal

    r = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    assert r.status_code == 201
    study_id = r.json()["id"]

    with SessionLocal() as s:
        events = s.execute(
            select(AuditEvent).where(AuditEvent.event_type == "study.created")
        ).scalars().all()
    matching = [e for e in events if (e.payload or {}).get("study_id") == study_id]
    assert len(matching) == 1
    assert matching[0].payload["initial_submission_id"]


def test_list_studies_newest_first(client: TestClient) -> None:
    r1 = client.post("/api/studies", json={"title": "First", "pi_name": "p1"})
    r2 = client.post("/api/studies", json={"title": "Second", "pi_name": "p2"})
    assert r1.status_code == r2.status_code == 201

    r = client.get("/api/studies")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 2
    assert body[0]["title"] == "Second"
    assert body[1]["title"] == "First"
    assert body[0]["document_count"] == 0
    assert body[0]["status"] == "draft"


def test_get_study_detail_404_on_missing(client: TestClient) -> None:
    r = client.get("/api/studies/does-not-exist")
    assert r.status_code == 404


def test_get_study_detail_returns_submissions_and_documents(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "T", "pi_name": "P"})
    sid = cr.json()["id"]

    r = client.get(f"/api/studies/{sid}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == sid
    assert body["status"] == "draft"
    assert len(body["submissions"]) == 1
    sub = body["submissions"][0]
    assert sub["kind"] == "initial"
    assert sub["submitted_at"] is None
    assert sub["documents"] == []
    assert len(sub["stages"]) == 6  # one row per StageName


def test_patch_study_updates_fields(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "Old", "pi_name": "PI"})
    sid = cr.json()["id"]

    r = client.patch(f"/api/studies/{sid}", json={"title": "New"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "New"
    assert r.json()["pi_name"] == "PI"  # unchanged


def test_patch_study_409_when_active(client: TestClient) -> None:
    from db.models import Study, StudyStatus
    from db.session import SessionLocal

    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    with SessionLocal() as s:
        study = s.get(Study, sid)
        study.status = StudyStatus.ACTIVE
        s.commit()

    r = client.patch(f"/api/studies/{sid}", json={"title": "x"})
    assert r.status_code == 409


def test_attach_document_201_and_audit(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]

    files = {"file": ("test.pdf", b"%PDF-1.4 minimal", "application/pdf")}
    r = client.post(
        f"/api/studies/{sid}/documents",
        files=files,
        data={"kind": "protocol"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "protocol"
    assert body["filename"] == "test.pdf"

    # Verify the document landed on the initial submission
    detail = client.get(f"/api/studies/{sid}").json()
    assert len(detail["submissions"][0]["documents"]) == 1


def test_attach_document_409_when_active(client: TestClient) -> None:
    from db.models import Study, StudyStatus
    from db.session import SessionLocal

    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    with SessionLocal() as s:
        s.get(Study, sid).status = StudyStatus.ACTIVE
        s.commit()

    files = {"file": ("t.pdf", b"%PDF", "application/pdf")}
    r = client.post(
        f"/api/studies/{sid}/documents", files=files, data={"kind": "protocol"}
    )
    assert r.status_code == 409


def test_attach_document_400_on_empty_upload(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    files = {"file": ("t.pdf", b"", "application/pdf")}
    r = client.post(
        f"/api/studies/{sid}/documents", files=files, data={"kind": "protocol"}
    )
    assert r.status_code == 400


def test_submit_for_review_transitions_draft_to_active(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    files = {"file": ("p.pdf", b"%PDF", "application/pdf")}
    client.post(f"/api/studies/{sid}/documents", files=files, data={"kind": "protocol"})

    r = client.post(f"/api/studies/{sid}/submit")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "active"
    assert body["submissions"][0]["submitted_at"] is not None


def test_submit_for_review_409_when_already_active(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    files = {"file": ("p.pdf", b"%PDF", "application/pdf")}
    client.post(f"/api/studies/{sid}/documents", files=files, data={"kind": "protocol"})
    client.post(f"/api/studies/{sid}/submit")

    r = client.post(f"/api/studies/{sid}/submit")
    assert r.status_code == 409


def test_submit_for_review_422_with_zero_documents(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    r = client.post(f"/api/studies/{sid}/submit")
    assert r.status_code == 422
