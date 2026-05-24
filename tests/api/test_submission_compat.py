"""GET /api/submissions/:id stays alive for Stage 2-6 panels (read-only)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import studies as studies_module
from app import create_app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(studies_module, "parse_and_deidentify", lambda doc_id: None)
    return TestClient(create_app())


def test_get_submission_detail_still_works(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sub_id = cr.json()["initial_submission_id"]

    r = client.get(f"/api/submissions/{sub_id}")
    assert r.status_code == 200, r.text
    assert r.json()["id"] == sub_id


def test_post_submissions_is_gone(client: TestClient) -> None:
    r = client.post("/api/submissions")
    assert r.status_code in (404, 405)


def test_list_submissions_is_gone(client: TestClient) -> None:
    r = client.get("/api/submissions")
    assert r.status_code in (404, 405)
