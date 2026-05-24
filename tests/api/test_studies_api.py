"""Tests for /api/studies endpoints."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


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
