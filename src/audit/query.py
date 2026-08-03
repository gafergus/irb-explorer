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
        stmt = stmt.where(
            cast(AuditEvent.payload, SAString).contains(filt.payload_contains)
        )
    if filt.event_types:
        clauses = []
        for spec in filt.event_types:
            if spec.endswith(".*"):
                clauses.append(AuditEvent.event_type.startswith(spec[:-1]))
            else:
                clauses.append(AuditEvent.event_type == spec)
        stmt = stmt.where(or_(*clauses))

    return stmt.order_by(AuditEvent.seq.desc())


def count_events(session: Session, filt: AuditFilter) -> int:
    from sqlalchemy import func

    inner = build_query(filt).subquery()
    return session.execute(select(func.count()).select_from(inner)).scalar_one()


def fetch_page(
    session: Session,
    filt: AuditFilter,
    *,
    cursor: str | None = None,
    limit: int = 100,
) -> tuple[list[AuditEvent], str | None]:
    """One page, newest first. Returns ``(rows, next_cursor)``.

    Cursor pagination on ``seq``, not OFFSET: the table is append-only, so
    OFFSET would silently skip rows as new events land mid-scroll.
    """
    stmt = build_query(filt)
    if cursor is not None:
        stmt = stmt.where(AuditEvent.seq < int(cursor))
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
