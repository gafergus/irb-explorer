"""One filter model, one query builder — used by BOTH browse and export.

This module exists so "what you see is exactly what you download" is true by
CONSTRUCTION rather than because two code paths happen to agree. Anything that
reads audit_events for a user must go through here.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import Select, cast, or_, select
from sqlalchemy import String as SAString
from sqlalchemy.orm import Session

from db.models import AuditEvent


class AuditFilter(BaseModel):
    """The single description of "which audit events"."""

    start: datetime | None = None
    end: datetime | None = None
    event_types: list[str] = []
    submission_id: str | None = None
    user: str | None = None
    payload_contains: str | None = None
    max_seq: int | None = None
    scopes: list[str] | None = None
    # `scopes` is not analyst-facing either, and unlike every other field here
    # it is never read off the query string: `api/admin/audit.py::_filter`
    # sets it from the authenticated user. It is the access rule, expressed as
    # a filter, and it rides the shared AuditFilter so that browse, summary,
    # facets and all three export formats inherit it BY CONSTRUCTION — the
    # same reason this module exists at all. Gating only `/export` would move
    # the hole rather than close it, because browse returns the same payloads
    # one page at a time.
    #
    # `None` means unrestricted and `[]` means nothing — see build_query for
    # why that distinction is load-bearing rather than pedantic.
    # Note: max_seq is not an analyst-facing filter — it is the upper chain
    # bound the export route pins itself to, so the manifest's head_hash /
    # row_count and the rows actually written describe the same instant even
    # though the body streams after the export's own audit event has landed.
    # Note: payload_contains searches the entire serialized JSON payload,
    # including both keys and values. A search for "model" matches both
    # {"model": "opus"} and {"response_model": "claude"}.


def build_query(filt: AuditFilter) -> Select:
    """Newest-first query for ``filt``. No pagination applied."""
    stmt = select(AuditEvent)

    # `is not None`, NOT a truthiness test. An empty list is a real answer —
    # "this caller may see nothing" — and `if filt.scopes:` would read it as
    # "no scope filter at all" and hand the whole table to precisely the
    # caller entitled to none of it. `in_([])` renders as a false predicate,
    # which is the right answer for an empty list.
    if filt.scopes is not None:
        stmt = stmt.where(AuditEvent.scope.in_(filt.scopes))
    if filt.start is not None:
        stmt = stmt.where(AuditEvent.timestamp >= filt.start)
    if filt.end is not None:
        stmt = stmt.where(AuditEvent.timestamp <= filt.end)
    if filt.max_seq is not None:
        stmt = stmt.where(AuditEvent.seq <= filt.max_seq)
    if filt.submission_id:
        stmt = stmt.where(AuditEvent.submission_id == filt.submission_id)
    if filt.user:
        stmt = stmt.where(
            or_(AuditEvent.user_id == filt.user, AuditEvent.user_id_fk == filt.user)
        )
    if filt.payload_contains:
        # autoescape=True, or LIKE's own metacharacters leak out of the search
        # box: `%` would match every row, `sub_1` would match `sub-1`, and a
        # literal `100%` would be unsearchable. Analysts type ids and payload
        # fragments here, and both wildcards occur in real ones.
        stmt = stmt.where(
            cast(AuditEvent.payload, SAString).contains(
                filt.payload_contains, autoescape=True
            )
        )
    if filt.event_types:
        clauses = []
        for spec in filt.event_types:
            if spec.endswith(".*"):
                clauses.append(AuditEvent.event_type.startswith(spec[:-1]))
            else:
                clauses.append(AuditEvent.event_type == spec)
        stmt = stmt.where(or_(*clauses))

    # Ordering and the fetch_page cursor both assume every audit_events row
    # has a non-NULL `seq`. That holds because audit/log.py is the only writer
    # and it always chains (enforced by
    # tests/audit/test_chain_writes.py::test_record_event_is_the_only_writer_in_src
    # — src/api/studies.py had six raw AuditEvent constructions before the
    # chain landed). If an unchained writer is ever reintroduced, its row
    # would appear on page 1 and then vanish from every later page (`seq <
    # cursor` is NULL-false), and would sort first on SQLite / last on
    # Postgres. verify_chain does flag such a row, so it is detected — but
    # this ordering would silently misreport before anyone ran verify.
    return stmt.order_by(AuditEvent.seq.desc())


def count_events(session: Session, filt: AuditFilter) -> int:
    from sqlalchemy import func

    inner = build_query(filt).subquery()
    return session.execute(select(func.count()).select_from(inner)).scalar_one()


#: ``audit_events.seq`` is a 32-bit INTEGER. Postgres enforces that range and
#: raises NumericValueOutOfRange — a 500 — for anything larger; SQLite accepts
#: any integer, which is why an over-range cursor looked harmless for months.
#: The value is the domain of the column, not a policy choice.
_MAX_SEQ = 2_147_483_647


def parse_cursor(cursor: str | None) -> int | None:
    """Turn an opaque cursor string into a ``seq`` bound, or raise ValueError.

    Cursors travel in URLs the spec wants pasteable and bookmarkable, so a
    stale or hand-edited one is an ordinary input, not an internal error.
    Raising ValueError here lets the route answer 4xx; a bare ``int(cursor)``
    inside the query builder produced an uncaught 500.

    The range check exists for the same reason as the type check, one backend
    later: `?cursor=999999999999999999` parses fine as an int and then blows up
    inside Postgres as an out-of-range comparison against an INT4 column. On
    SQLite it simply matched nothing. A hand-edited URL must not be able to
    produce a 500 on either backend.
    """
    if cursor is None or cursor == "":
        return None
    try:
        value = int(cursor)
    except ValueError as exc:
        raise ValueError(f"cursor must be an integer seq, got {cursor!r}") from exc
    if not -_MAX_SEQ - 1 <= value <= _MAX_SEQ:
        raise ValueError(
            f"cursor {value} is outside the range of audit_events.seq "
            f"(max {_MAX_SEQ})"
        )
    return value


def fetch_page(
    session: Session,
    filt: AuditFilter,
    *,
    cursor: str | None = None,
    limit: int = 100,
) -> tuple[list[AuditEvent], str | None]:
    """One page, newest first. Returns ``(rows, next_cursor)``.

    Cursor pagination on ``seq``, not OFFSET: the table is append-only, so
    OFFSET would silently skip rows as new events land mid-scroll. (Same
    non-NULL `seq` assumption as build_query's ordering — see the note there.)

    ``limit`` must be >= 1. Callers coming from HTTP should constrain it at
    the route so a bad value is a 422; the guard here exists so no caller can
    reach ``rows[limit - 1]`` with a zero or negative limit, which indexed
    backwards into the page and raised IndexError.
    """
    if limit < 1:
        raise ValueError(f"limit must be >= 1, got {limit}")
    stmt = build_query(filt)
    bound = parse_cursor(cursor)
    if bound is not None:
        stmt = stmt.where(AuditEvent.seq < bound)
    rows = list(session.execute(stmt.limit(limit + 1)).scalars())
    next_cursor = str(rows[limit - 1].seq) if len(rows) > limit else None
    return rows[:limit], next_cursor


def iter_events(session: Session, filt: AuditFilter, *, chunk: int = 1000):
    """Stream every matching row oldest-first, for export.

    ``yield_per`` keeps a 50k-row export from materialising in memory.
    Chronological here because an exported record reads as a chronology.
    """
    stmt = build_query(filt).order_by(None).order_by(AuditEvent.seq.asc())
    yield from session.execute(stmt.execution_options(yield_per=chunk)).scalars()
