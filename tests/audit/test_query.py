"""Filter → query. Both browse and export use this; see the invariant test."""

from __future__ import annotations

from datetime import datetime, timedelta

from audit.log import record_event
from audit.query import AuditFilter, count_events, fetch_page
from db.session import SessionLocal


def _seed() -> None:
    record_event(event_type="juris.gate_ran", submission_id="sub-1", user_id="a@x.org")
    record_event(event_type="juris.gate_decided", submission_id="sub-1", user_id="b@x.org")
    record_event(event_type="review.check_ran", submission_id="sub-2", user_id="a@x.org")
    record_event(event_type="llm.call", payload={"model": "opus"})


def _count(**kw) -> int:
    with SessionLocal() as s:
        return count_events(s, AuditFilter(**kw))


def test_empty_filter_returns_everything():
    _seed()
    assert _count() == 4


def test_filter_by_exact_event_type():
    _seed()
    assert _count(event_types=["llm.call"]) == 1


def test_filter_by_namespace_glob():
    """One chip for 'everything jurisdictional' instead of four."""
    _seed()
    assert _count(event_types=["juris.*"]) == 2


def test_filter_by_submission():
    _seed()
    assert _count(submission_id="sub-1") == 2


def test_filter_by_user_matches_user_id():
    _seed()
    assert _count(user="a@x.org") == 2


def test_filter_by_payload_text():
    _seed()
    assert _count(payload_contains="opus") == 1


def test_filter_by_date_range():
    _seed()
    future = datetime.utcnow() + timedelta(days=1)
    assert _count(start=future) == 0
    assert _count(end=future) == 4


def test_filters_combine_as_and():
    _seed()
    assert _count(submission_id="sub-1", event_types=["juris.gate_ran"]) == 1


def test_pagination_walks_every_row_exactly_once():
    _seed()
    seen: list[str] = []
    cursor = None
    with SessionLocal() as s:
        while True:
            rows, cursor = fetch_page(s, AuditFilter(), cursor=cursor, limit=3)
            seen.extend(r.id for r in rows)
            if cursor is None:
                break
    assert len(seen) == 4
    assert len(set(seen)) == 4
