"""Filter → query. Both browse and export use this; see the invariant test."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from audit.log import record_event
from audit.query import AuditFilter, build_query, count_events, fetch_page, iter_events
from db.session import SessionLocal
from conftest import ensure_submissions


def _seed() -> None:
    ensure_submissions("sub-1", "sub-2")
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


def test_namespace_glob_is_a_prefix_match_not_a_substring_match():
    """A mid-string occurrence must NOT match.

    Without this counterexample, startswith("juris.") and contains("juris.")
    are indistinguishable and the glob test passes either way.
    """
    _seed()
    record_event(event_type="sub.juris.impostor", payload={})
    assert _count(event_types=["juris.*"]) == 2  # not 3


def test_pagination_when_total_is_an_exact_multiple_of_page_size():
    """The limit+1 probe must not yield a phantom empty final page."""
    _seed()  # 4 events
    with SessionLocal() as s:
        rows, cursor = fetch_page(s, AuditFilter(), cursor=None, limit=4)
    assert len(rows) == 4
    assert cursor is None


def test_iter_events_streams_chronologically_and_respects_the_filter():
    """iter_events is the export half of "what you see is what you download".

    It orders ASCENDING (an exported record reads as a chronology) while
    build_query orders DESCENDING (the screen reads newest-first). The
    .order_by(None) reset is what stops those stacking — without a test, a
    refactor that drops it ships exports in the wrong order silently.
    """
    _seed()
    with SessionLocal() as s:
        seqs = [e.seq for e in iter_events(s, AuditFilter())]
    assert seqs == sorted(seqs), "export order must be chronological (ascending)"

    with SessionLocal() as s:
        types = [
            e.event_type
            for e in iter_events(s, AuditFilter(event_types=["juris.*"]))
        ]
    assert types == ["juris.gate_ran", "juris.gate_decided"]


def test_payload_search_treats_like_wildcards_literally():
    """`%` and `_` are LIKE metacharacters; analysts type them as data.

    Without autoescape, `payload_contains=%` matched EVERY row and `a_c`
    matched `abc` — so a search for `100%` or `sub_1` silently returns the
    wrong set and a literal `%` is unsearchable.
    """
    record_event(event_type="llm.call", payload={"note": "abc"})
    record_event(event_type="llm.call", payload={"note": "a_c"})
    record_event(event_type="llm.call", payload={"note": "100% done"})

    assert _count(payload_contains="a_c") == 1  # not 2 — must not match "abc"
    assert _count(payload_contains="%") == 1  # not every row
    assert _count(payload_contains="100%") == 1


def test_fetch_page_rejects_a_non_numeric_cursor():
    """A stale bookmark is ordinary input, not an internal error.

    `?cursor=abc` used to reach a bare int() and surface as a 500.
    """
    _seed()
    with SessionLocal() as s:
        with pytest.raises(ValueError):
            fetch_page(s, AuditFilter(), cursor="abc")


def test_fetch_page_rejects_a_non_positive_limit():
    """limit<1 indexed backwards into the page (`rows[-2]`) and raised
    IndexError; limit=0 returned zero rows WITH a next_cursor, a "load more"
    loop that never terminates."""
    _seed()
    with SessionLocal() as s:
        for bad in (0, -1):
            with pytest.raises(ValueError):
                fetch_page(s, AuditFilter(), limit=bad)


def test_iter_events_and_build_query_select_the_same_rows():
    """The invariant at module level: one filter, one set of events."""
    _seed()
    filt = AuditFilter(submission_id="sub-1")
    with SessionLocal() as s:
        browsed = {e.id for e in s.execute(build_query(filt)).scalars()}
        exported = {e.id for e in iter_events(s, filt)}
    assert browsed == exported
