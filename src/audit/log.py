"""Append-only audit trail.

Per design.md §5.12: build this from day one. Do not retrofit. Every state
transition (upload, parse-start, parse-done, deid-start, deid-done,
deid-needs-review, …) records here so the IRB office sees exactly what
happened and when.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from db.models import AuditEvent
from db.session import SessionLocal


def record_event(
    *,
    event_type: str,
    submission_id: str | None = None,
    user_id: str | None = None,
    payload: dict[str, Any] | None = None,
    session: Session | None = None,
) -> AuditEvent:
    """Persist one audit event. If `session` is None, opens its own and commits."""
    own_session = session is None
    s = session or SessionLocal()
    try:
        event = AuditEvent(
            event_type=event_type,
            submission_id=submission_id,
            user_id=user_id,
            payload=payload or {},
        )
        s.add(event)
        if own_session:
            s.commit()
            s.refresh(event)
        else:
            s.flush()
        return event
    finally:
        if own_session:
            s.close()
