"""The five audit endpoints, plus the invariant that justifies query.py."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import create_app
from audit.log import record_event
from db.models import AuditEvent
from db.session import SessionLocal


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    # Prime the dev admin row (and its auth.user_created /
    # auth.bootstrap_admin_granted audit events) BEFORE any test seeds its
    # own events, so assertions on exact event counts/totals aren't polluted
    # by the first-request bookkeeping. Same pattern as
    # tests/api/admin/test_users_api.py.
    from auth.dependency import get_current_user

    get_current_user(authorization=None)
    return TestClient(create_app())


def _seed(n: int = 5) -> None:
    for i in range(n):
        record_event(event_type="llm.call", submission_id=f"sub-{i % 2}", payload={"n": i})


def test_events_returns_rows_and_a_cursor(client):
    _seed(5)
    r = client.get("/api/admin/audit/events?limit=2")
    assert r.status_code == 200
    body = r.json()
    assert len(body["events"]) == 2
    assert body["next_cursor"] is not None


def test_events_respects_the_filter(client):
    _seed(5)
    r = client.get("/api/admin/audit/events?submission_id=sub-1")
    assert r.status_code == 200
    assert all(e["submission_id"] == "sub-1" for e in r.json()["events"])


def test_summary_aggregates_without_returning_rows(client):
    """Filtered to event_types=llm.call: the dev-admin fixture itself lands
    auth.user_created / auth.bootstrap_admin_granted rows on first use (see
    tests/api/admin/test_users_api.py), so an unfiltered total would count
    fixture bookkeeping alongside the 5 seeded events. Filtering scopes the
    assertion to what this test actually seeded, matching
    test_events_respects_the_filter's approach on the /events endpoint."""
    _seed(5)
    r = client.get("/api/admin/audit/summary?event_types=llm.call")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 5
    assert any(t["event_type"] == "llm.call" for t in body["by_type"])
    assert body["by_day"]


def test_summary_failure_count_catches_both_naming_shapes(client):
    """Failure event types use two shapes in src/: `foo_failed` (six sites,
    e.g. triage.run_failed, review.check_failed) and `foo.failed` (two
    sites, both in pipeline.py: parse.failed, deid.failed — Stage-1 intake,
    the path every submission takes before anything else). The `failures`
    KPI must count both shapes."""
    record_event(event_type="review.check_failed", payload={})
    record_event(event_type="parse.failed", payload={})  # dot-separated
    record_event(event_type="deid.failed", payload={})  # dot-separated
    record_event(event_type="llm.call", payload={})  # not a failure
    r = client.get(
        "/api/admin/audit/summary"
        "?event_types=review.*&event_types=parse.*"
        "&event_types=deid.*&event_types=llm.call"
    )
    assert r.status_code == 200
    assert r.json()["failures"] == 3


def test_facets_lists_present_event_types(client):
    _seed(2)
    r = client.get("/api/admin/audit/facets")
    assert "llm.call" in r.json()["event_types"]


def test_verify_reports_a_clean_chain(client):
    _seed(3)
    r = client.get("/api/admin/audit/verify")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_what_you_see_is_what_you_download(client):
    """THE invariant. Browse and export must select the same rows."""
    _seed(10)
    query = "submission_id=sub-1"

    seen: list[str] = []
    cursor = ""
    while True:
        url = f"/api/admin/audit/events?{query}&limit=3"
        if cursor:
            url += f"&cursor={cursor}"
        body = client.get(url).json()
        seen.extend(e["id"] for e in body["events"])
        cursor = body["next_cursor"]
        if not cursor:
            break

    lines = client.get(
        f"/api/admin/audit/export?{query}&format=jsonl&redaction=full"
    ).text.strip().splitlines()
    exported = [json.loads(ln)["id"] for ln in lines[1:]]

    assert sorted(seen) == sorted(exported)
    assert seen


def test_export_writes_one_audit_exported_event(client):
    _seed(2)
    client.get("/api/admin/audit/export?format=csv&redaction=full")
    with SessionLocal() as s:
        rows = [
            e
            for e in s.query(AuditEvent).all()
            if e.event_type == "audit.exported"
        ]
    assert len(rows) == 1
    assert rows[0].payload["format"] == "csv"
    assert len(rows[0].payload["head_hash"]) == 64


def test_pdf_over_cap_returns_422_with_guidance(client, monkeypatch):
    monkeypatch.setattr("audit.export.PDF_MAX_EVENTS", 1)
    _seed(3)
    r = client.get("/api/admin/audit/export?format=pdf&redaction=full")
    assert r.status_code == 422
    assert "CSV" in r.json()["detail"] or "JSONL" in r.json()["detail"]


def test_export_still_works_when_the_chain_is_broken(client):
    """A broken chain is evidence to investigate, not a reason to withhold
    the record an investigator needs."""
    _seed(3)
    with SessionLocal() as s:
        row = s.query(AuditEvent).filter(AuditEvent.seq == 2).one()
        row.payload = {"tampered": True}
        s.commit()
    r = client.get("/api/admin/audit/export?format=jsonl&redaction=full")
    assert r.status_code == 200
    manifest = json.loads(r.text.splitlines()[0])["_manifest"]
    assert manifest["chain_ok"] is False


def test_non_admin_is_refused():
    client = TestClient(create_app())
    assert client.get("/api/admin/audit/events").status_code in (401, 403)
