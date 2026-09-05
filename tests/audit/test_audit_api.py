"""The six audit endpoints, plus the invariant that justifies query.py."""

from __future__ import annotations

import json

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import create_app
from audit.export import PDF_MAX_EVENTS
from audit.log import record_event
from db.models import AuditEvent, User
from db.session import SessionLocal
from conftest import ensure_submissions
from settings.store import reset_fernet_cache

# A real Fernet key, for the tests that toggle the settings-store key on and
# off to prove the pre-flight and the export route read the same condition.
_FERNET_KEY = Fernet.generate_key().decode()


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
    ensure_submissions("sub-0", "sub-1")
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


def test_redacted_export_without_the_settings_key_is_a_503_not_a_500(client, monkeypatch):
    """Found by a live smoke test, not the suite: `make dev` never sets
    SETTINGS_ENCRYPTION_KEY, and get_or_create_salt() needs it to read/write
    the HMAC salt in the encrypted settings store. Unhandled, that RuntimeError
    reached the client as a bare 500 with no indication of what was wrong.

    The route now catches the missing-key condition narrowly and reports a
    503 naming SETTINGS_ENCRYPTION_KEY and how to generate one.
    """
    _seed(3)
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", "")
    reset_fernet_cache()

    r = client.get("/api/admin/audit/export?format=jsonl&redaction=redacted")

    assert r.status_code == 503
    detail = r.json()["detail"]
    assert "SETTINGS_ENCRYPTION_KEY" in detail
    assert "full" in detail.lower()


def test_full_export_still_works_without_the_settings_key(client, monkeypatch):
    """Full-mode export needs no salt, so it must be unaffected by the same
    missing-key condition that breaks redacted export above."""
    _seed(3)
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", "")
    reset_fernet_cache()

    r = client.get("/api/admin/audit/export?format=jsonl&redaction=full")

    assert r.status_code == 200
    lines = r.text.strip().splitlines()
    assert len(lines) > 1  # manifest line + at least one event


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


def test_export_row_count_survives_a_write_racing_into_the_manifest_window(
    client, monkeypatch
):
    """The re-count in `export()` — `manifest["row_count"] = total =
    count_events(s, filt)`, run again AFTER `filt` is pinned to
    `manifest["head_seq"]` — guards a real race: `count_events` runs BEFORE
    `build_manifest`, and `head_seq` is read inside `verify_chain`, which
    `build_manifest` calls. A write landing in that window is included in
    `head_seq` (and therefore in the pinned, streamed body) but not in the
    FIRST count, so without the re-count `row_count` would understate the
    file by exactly one row.

    Forced deterministically rather than relying on real thread/connection
    timing: `verify_chain` is wrapped so that, the one time `build_manifest`
    calls it for this export, it first writes one more event into the SAME
    session — i.e. exactly the window between the first `count_events` call
    (already evaluated, and stale) and the head read inside `verify_chain`.
    Reverting the re-count line makes this fail; see the fix report for the
    observed failure.
    """
    _seed(3)

    import audit.export as export_mod

    real_verify_chain = export_mod.verify_chain
    state = {"raced": False}

    def _racing_verify_chain(session, *args, **kwargs):
        if not state["raced"]:
            state["raced"] = True
            # Deliberately its OWN session, committed immediately — not
            # `session=session`. `export()`'s `with SessionLocal() as s:`
            # block never itself commits (its own work is read-only in the
            # non-racy path), so a write flushed onto that shared session
            # would be silently discarded when the block closes rather than
            # landing for the later, separately-sessioned body stream to see.
            # A real concurrent writer commits independently, same as this.
            record_event(event_type="llm.call", payload={"race": True})
        return real_verify_chain(session, *args, **kwargs)

    monkeypatch.setattr("audit.export.verify_chain", _racing_verify_chain)

    r = client.get("/api/admin/audit/export?format=jsonl&redaction=full")
    assert state["raced"], "the race was never injected — test is not exercising it"
    lines = r.text.strip().splitlines()
    manifest = json.loads(lines[0])["_manifest"]
    rows = [json.loads(ln) for ln in lines[1:]]

    assert len(rows) == manifest["row_count"]
    assert any(row["payload"].get("race") is True for row in rows), (
        "the raced-in event should have landed inside the pinned body"
    )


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


def test_malformed_cursor_is_a_422_not_a_500(client):
    """The spec wants filter state URL-synced and pasteable, which makes a
    stale bookmark ordinary traffic. `int("abc")` used to escape as a 500."""
    _seed(2)
    r = client.get("/api/admin/audit/events?cursor=abc")
    assert r.status_code == 422


def test_oversized_cursor_is_a_422_not_a_500(client):
    """A 21-digit cursor passed the old `^\\d+$` pattern, then hit a bare
    `int()` comparison against SQLite's signed-64-bit `seq` column and raised
    `OverflowError` — a 500, reachable from a hand-edited or pasted URL, the
    exact failure class the pattern was supposed to keep out."""
    _seed(2)
    r = client.get("/api/admin/audit/events?cursor=" + "1" * 21)
    assert r.status_code == 422


def test_cursor_boundary_is_the_columns_real_domain(client):
    """The ceiling is INT4 max, because that is what `audit_events.seq` IS.

    This test used to assert an 18-digit cursor returned 200, on the reasoning
    that 18 digits sits comfortably inside int64. That reasoning was
    SQLite-specific: `seq` is `sa.Integer()`, which is int64 on SQLite but
    INT4 on Postgres, where comparing against 999999999999999999 raises
    NumericValueOutOfRange — a 500 from a hand-edited URL, which is the exact
    failure class this family of tests exists to prevent.

    Behaviour change, deliberate: an over-range cursor is now 422 on BOTH
    backends rather than 200 on one and 500 on the other.
    """
    _seed(2)
    # In range: a cursor that matches nothing is a normal empty page.
    r = client.get("/api/admin/audit/events?cursor=2147483647")
    assert r.status_code == 200
    # One past the column's domain.
    r = client.get("/api/admin/audit/events?cursor=2147483648")
    assert r.status_code == 422
    r = client.get("/api/admin/audit/events?cursor=" + "9" * 18)
    assert r.status_code == 422


def test_empty_cursor_behaves_identically_to_no_cursor(client):
    """`parse_cursor` already treats "" as "no cursor" — but the route's old
    `^\\d+$` pattern required at least one digit and rejected the bare
    `?cursor=` a URL-synced control can easily emit before 422 ever got the
    chance to defer to that logic."""
    _seed(5)
    omitted = client.get("/api/admin/audit/events?limit=2")
    assert omitted.status_code == 200
    empty = client.get("/api/admin/audit/events?cursor=&limit=2")
    assert empty.status_code == 200
    assert empty.json() == omitted.json()


def test_out_of_range_limits_are_422_not_500_or_an_endless_loop(client):
    """limit=-1 reached `rows[-2]` and raised IndexError (500). limit=0
    returned zero events WITH a non-null next_cursor, so a "load more" loop
    never terminates."""
    _seed(3)
    assert client.get("/api/admin/audit/events?limit=-1").status_code == 422
    assert client.get("/api/admin/audit/events?limit=0").status_code == 422
    assert client.get("/api/admin/audit/events?limit=501").status_code == 422
    assert client.get("/api/admin/audit/events?limit=500").status_code == 200


def test_export_populates_the_joinable_user_fk(client):
    """user_id_fk was a column four surfaces were built on and no writer
    filled: the query.py OR-clause, redact.py's pseudonymisation, and the CSV
    column were all dead. The export route holds a real authenticated User,
    so it is the first site to make the column real."""
    _seed(2)
    client.get("/api/admin/audit/export?format=csv&redaction=full")
    with SessionLocal() as s:
        row = (
            s.query(AuditEvent)
            .filter(AuditEvent.event_type == "audit.exported")
            .one()
        )
        assert row.user_id_fk
        # It is a FK: the value must name a real users row.
        assert s.get(User, row.user_id_fk) is not None
        fk = row.user_id_fk

    # Filtering by the FK value now finds the row — the dead half of the
    # AuditFilter.user OR-clause. The exported row's own `user_id` is the
    # admin's EMAIL, not this id, so its presence here can only come from the
    # user_id_fk side of the OR.
    body = client.get(f"/api/admin/audit/events?user={fk}").json()
    exported = [e for e in body["events"] if e["event_type"] == "audit.exported"]
    assert len(exported) == 1
    assert exported[0]["user_id"] != fk
    assert exported[0]["user_id_fk"] == fk


def test_populating_the_user_fk_does_not_invalidate_earlier_rows(client):
    """compute_row_hash has ALWAYS hashed user_id_fk, so rows written before
    anything populated it hashed "" and stay valid. Populating the column
    must not retroactively break the chain."""
    _seed(3)  # rows with user_id_fk NULL
    client.get("/api/admin/audit/export?format=csv&redaction=full")  # row WITH it
    r = client.get("/api/admin/audit/verify")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_redacted_export_pseudonymises_the_populated_user_fk(client):
    """_IDENTITY_COLUMNS already covers user_id_fk — confirmed here rather
    than assumed, now that a real value flows through it."""
    _seed(2)
    client.get("/api/admin/audit/export?format=csv&redaction=full")
    with SessionLocal() as s:
        raw_fk = (
            s.query(AuditEvent)
            .filter(AuditEvent.event_type == "audit.exported")
            .one()
            .user_id_fk
        )

    lines = client.get(
        "/api/admin/audit/export?format=jsonl&redaction=redacted"
    ).text.strip().splitlines()
    exported = [json.loads(ln) for ln in lines[1:]]
    fks = [e["user_id_fk"] for e in exported if e["user_id_fk"]]

    assert fks, "the audit.exported row should carry a user_id_fk"
    assert raw_fk not in fks
    assert all(len(v) == 16 for v in fks)  # HMAC pseudonym, not the raw id


def test_export_capability_reports_redacted_unavailable_without_the_key(
    client, monkeypatch
):
    """The pre-flight the UI needs: export controls are navigation links, so
    the 503 from `?redaction=redacted` cannot be caught in JS. The panel has
    to know *before* the click."""
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", "")
    reset_fernet_cache()

    body = client.get("/api/admin/audit/export-capability").json()

    assert body["full"]["available"] is True
    assert body["full"]["reason"] is None
    assert body["redacted"]["available"] is False
    assert "SETTINGS_ENCRYPTION_KEY" in body["redacted"]["reason"]


def test_export_capability_agrees_with_what_the_export_route_does(
    client, monkeypatch
):
    """Both halves read the SAME detection (_redaction_unavailable_reason),
    so a pre-flight that says "unavailable" and a route that would serve the
    file (or the reverse) is not expressible. Asserted rather than assumed,
    because the failure mode is a permanently-greyed-out button nobody can
    explain."""
    _seed(2)
    for key, expect_available in (("", False), (_FERNET_KEY, True)):
        monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", key)
        reset_fernet_cache()

        cap = client.get("/api/admin/audit/export-capability").json()
        served = client.get(
            "/api/admin/audit/export?format=jsonl&redaction=redacted"
        )

        assert cap["redacted"]["available"] is expect_available
        assert (served.status_code == 200) is expect_available
        if not expect_available:
            assert served.json()["detail"] == cap["redacted"]["reason"]


def test_export_capability_serves_the_pdf_cap_the_renderer_enforces(client):
    """The cap is served, not duplicated in the frontend: a UI that hardcodes
    5,000 while export.py enforces something else either blocks a legal export
    or lets an over-cap one through to an uncatchable 413."""
    body = client.get("/api/admin/audit/export-capability").json()
    assert body["pdf_max_events"] == PDF_MAX_EVENTS


@pytest.mark.parametrize("path", ["events", "export-capability"])
def test_someone_who_administers_nothing_is_refused_at_the_door(path):
    """The gate is weak on purpose, and this is where "weak" stops.

    The router asks `require_any_module_admin()`, because since migration
    0030 the ROWS carry the module and `_filter` narrows them per caller —
    "which rows are yours" is the real question, not "may you open the
    screen". But a caller who administers nothing is still refused before any
    of that runs, rather than being handed an empty page: a 200 with no rows
    says "there is nothing here", which is a different and false statement.

    403, not the 404 this answered while the router sat on
    `require_module_admin(IRB_REVIEW)`. The 404 hid a module from someone
    with no role in it; this surface belongs to no single module any more, so
    there is no such secret to keep.

    Mutation: drop `dependencies=` from `api/admin/audit.py`'s router. This
    fails with 200 — and `visible_scopes` would have returned `[]`, so the
    caller would see a plausible, empty audit trail.
    """
    client = TestClient(create_app())
    assert client.get(f"/api/admin/audit/{path}").status_code == 403


@pytest.mark.parametrize("path", ["events", "export-capability"])
def test_an_irb_review_analyst_gets_a_403(path):
    """Membership is not administration, and reading the trail is the larger
    privilege: an analyst works on studies, an admin reads the record of
    every study in the module.

    This is the half `visible_scopes` alone would not hold — it filters on
    `role is ModuleRole.ADMIN`, so an analyst would get `[]` and an empty
    page rather than a refusal, which reads as "nothing happened".

    Mutation: change the router's gate to `require_module_member(
    Module.IRB_REVIEW)`. This fails with 200.
    """
    from auth.dependency import AuthUser, get_current_user
    from auth.roles import Module, ModuleRole

    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="analyst",
        subject_id="test:analyst",
        email="analyst@example.test",
        module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
    )
    assert TestClient(app).get(f"/api/admin/audit/{path}").status_code == 403
