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


def test_pdf_over_cap_returns_413_with_a_string_detail(client, monkeypatch):
    """413, not 422.

    FastAPI already uses 422 for request-validation errors, whose `detail` is
    a LIST of error objects. Reusing it for the cap would force any client
    that wants to show the message to discriminate two `detail` shapes at one
    status — and this one is a real "your request is too big", which is what
    413 means.
    """
    monkeypatch.setattr("audit.export.PDF_MAX_EVENTS", 1)
    _seed(3)
    r = client.get("/api/admin/audit/export?format=pdf&redaction=full")
    assert r.status_code == 413
    detail = r.json()["detail"]
    assert isinstance(detail, str)
    assert "CSV" in detail or "JSONL" in detail


def test_export_body_row_count_matches_the_manifest(client):
    """The manifest must describe the file it is in.

    The body streams in a NEW session, after the export's own audit.exported
    event has landed — so an unbounded query returns that event too, and the
    file carries one more row than its own header claims.
    """
    _seed(5)
    lines = client.get(
        "/api/admin/audit/export?format=jsonl&redaction=full"
    ).text.strip().splitlines()

    manifest = json.loads(lines[0])["_manifest"]
    rows = [json.loads(ln) for ln in lines[1:]]

    assert len(rows) == manifest["row_count"]
    assert not any(r["event_type"] == "audit.exported" for r in rows)


def test_last_exported_row_hashes_to_the_manifest_head(client):
    """The auditor check, made real.

    A manifest's head_hash is only a witness if the file it heads actually
    ends at that head. Rows stream oldest-first, so the last row of an
    unfiltered export is the chain tail the manifest names.
    """
    _seed(5)
    lines = client.get(
        "/api/admin/audit/export?format=jsonl&redaction=full"
    ).text.strip().splitlines()

    manifest = json.loads(lines[0])["_manifest"]
    last = json.loads(lines[-1])

    assert last["row_hash"] == manifest["head_hash"]
    assert last["seq"] == manifest["head_seq"]


def test_event_and_summary_rows_are_typed_in_the_schema(client):
    """The timeline and both charts are built on these three shapes.

    A `list[dict]` response model makes openapi-typescript emit
    `Record<string, unknown>[]`, which would put the one screen that reads
    the audit trail outside the compiler's reach.
    """
    schema = client.get("/openapi.json").json()["components"]["schemas"]

    assert schema["EventsPage"]["properties"]["events"]["items"]["$ref"].endswith(
        "AuditEventOut"
    )
    assert schema["Summary"]["properties"]["by_type"]["items"]["$ref"].endswith(
        "TypeCount"
    )
    assert schema["Summary"]["properties"]["by_day"]["items"]["$ref"].endswith(
        "DayCount"
    )
    for field in ("event_type", "seq", "row_hash", "user_id", "payload"):
        assert field in schema["AuditEventOut"]["properties"]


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
