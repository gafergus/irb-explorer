"""Archiving a study hides it. It does not close it.

The distinction is the whole point of the feature having its own column.
Closing a study is a regulatory act: it anchors the retention clock (SME ask
G4 — "retain 3 years after the study closes", 45 CFR 46.115(b)) and the
sweeper begins tombstoning documents from it. Archiving is an analyst tidying
a long list.

Had they shared `closed_at`, tidying up would have quietly started a
countdown to deleting evidence. These tests exist so that stays true.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import create_app
from db.models import Study
from db.session import SessionLocal


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _make_study(client: TestClient, title: str = "Archivable study") -> str:
    resp = client.post(
        "/api/studies",
        json={"title": title, "pi_name": "Dr. Ellery", "description": "x"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_a_new_study_is_not_archived(client: TestClient) -> None:
    study_id = _make_study(client)
    ids = [s["id"] for s in client.get("/api/studies").json()]
    assert study_id in ids


def test_archiving_removes_it_from_the_list(client: TestClient) -> None:
    study_id = _make_study(client)
    assert client.post(f"/api/studies/{study_id}/archive").status_code == 200

    active = [s["id"] for s in client.get("/api/studies").json()]
    assert study_id not in active

    archived = [s["id"] for s in client.get("/api/studies?archived=true").json()]
    assert study_id in archived


def test_the_two_lists_are_disjoint(client: TestClient) -> None:
    """A list showing both would defeat the point of archiving."""
    kept = _make_study(client, "Kept")
    hidden = _make_study(client, "Hidden")
    client.post(f"/api/studies/{hidden}/archive")

    active = {s["id"] for s in client.get("/api/studies").json()}
    archived = {s["id"] for s in client.get("/api/studies?archived=true").json()}
    assert not (active & archived)
    assert kept in active and hidden in archived


def test_restoring_puts_it_back(client: TestClient) -> None:
    study_id = _make_study(client)
    client.post(f"/api/studies/{study_id}/archive")
    assert client.post(f"/api/studies/{study_id}/unarchive").status_code == 200
    assert study_id in [s["id"] for s in client.get("/api/studies").json()]


def test_archiving_does_not_close_the_study(client: TestClient) -> None:
    """The property this feature exists to preserve.

    `closed_at` is the retention anchor. If archiving set it, an analyst
    tidying their list would start a 3-year clock ending in purged documents.
    """
    study_id = _make_study(client)
    client.post(f"/api/studies/{study_id}/archive")
    with SessionLocal() as s:
        study = s.get(Study, study_id)
        assert study.archived_at is not None
        assert study.closed_at is None, "archiving must never anchor retention"
        assert study.status != "closed", "archiving must not change study status"


def test_archive_is_idempotent(client: TestClient) -> None:
    """The button can be double-clicked; that is not an error."""
    study_id = _make_study(client)
    first = client.post(f"/api/studies/{study_id}/archive")
    second = client.post(f"/api/studies/{study_id}/archive")
    assert first.status_code == second.status_code == 200
    with SessionLocal() as s:
        assert s.get(Study, study_id).archived_at is not None


def test_unarchive_is_idempotent(client: TestClient) -> None:
    study_id = _make_study(client)
    assert client.post(f"/api/studies/{study_id}/unarchive").status_code == 200
    with SessionLocal() as s:
        assert s.get(Study, study_id).archived_at is None


def test_archiving_an_unknown_study_is_404(client: TestClient) -> None:
    assert client.post("/api/studies/no-such-id/archive").status_code == 404
    assert client.post("/api/studies/no-such-id/unarchive").status_code == 404


def test_both_transitions_are_audited(client: TestClient) -> None:
    """Archiving is reversible housekeeping, but it still changes what an
    analyst sees, so the trail records who hid what and when."""
    from sqlalchemy import select

    from db.models import AuditEvent

    study_id = _make_study(client)
    client.post(f"/api/studies/{study_id}/archive")
    client.post(f"/api/studies/{study_id}/unarchive")

    with SessionLocal() as s:
        kinds = [
            e.event_type
            for e in s.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type.in_(["study.archived", "study.unarchived"])
                )
            ).all()
        ]
    assert "study.archived" in kinds
    assert "study.unarchived" in kinds