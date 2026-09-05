"""Append-only audit trail.

Per design.md §5.12: build this from day one. Do not retrofit. Every state
transition (upload, parse-start, parse-done, deid-start, deid-done,
deid-needs-review, …) records here so the IRB office sees exactly what
happened and when.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from attribution import actor_display_name
from audit.chain import append_to_chain
from audit.scope import scope_for_event
from db.models import AuditEvent
from db.session import SessionLocal


def record_event(
    *,
    event_type: str,
    submission_id: str | None = None,
    user_id: str | None = None,
    user_id_fk: str | None = None,
    user_name: str | None = None,
    payload: dict[str, Any] | None = None,
    session: Session | None = None,
) -> AuditEvent:
    """Persist one audit event. If `session` is None, opens its own and commits.

    ``user_id`` is the free-form actor STRING that rides every audit row (an
    email, or a User.id, depending on the call site) — grep-friendly and
    continuous with pre-auth history. ``user_id_fk`` is the acting
    ``users.id``; pass it only from call sites that hold an authenticated
    User. It stopped being a foreign key in migration 0031 — an audit row has
    to keep naming its actor after that account is deleted — so an id with no
    user behind it is stored rather than refused. It is what makes the FK column joinable, the
    ``AuditFilter.user`` OR-clause in audit/query.py meaningful, and the
    ``user_id_fk`` column in the CSV export non-empty — all three of which
    were built against a column no writer populated.

    **`scope` is derived here and is deliberately not a parameter.** Which
    module an event belongs to is a property of the event type (and, for the
    four module-role events, of the payload it already carries) — not of the
    call site, and there are over a hundred call sites: a hundred chances to
    pass the wrong one, with a failure mode (a row visible to people who
    should not see it) that nobody reports because nobody sees it. Deriving it
    at the one sanctioned writer means a new event type is classified in
    `audit/scope.py` or the structural test fails; it cannot be classified
    ad hoc, one caller at a time. Note that `payload` is passed to
    `scope_for_event` BEFORE the `or {}` below — an event type in
    `MODULE_FROM_PAYLOAD` with no payload at all gets the fail-closed
    fallback, which is the same answer either way.

    ``user_name`` is the attribution snapshot that rides beside ``user_id_fk``
    (migration 0031): the display name that id resolved to at the moment of
    the event, so the row still names a person after the account is deleted.
    Callers do not normally pass it — it is resolved here from ``user_id_fk``,
    once, on the session already open, which is a primary-key lookup that the
    identity map usually answers without a query. Pass it explicitly only when
    the acting user is known but their row is not readable from this session.
    """
    own_session = session is None
    s = session or SessionLocal()
    try:
        event = AuditEvent(
            event_type=event_type,
            submission_id=submission_id,
            user_id=user_id,
            user_id_fk=user_id_fk,
            user_name=user_name or actor_display_name(s, user_id_fk),
            payload=payload or {},
            scope=scope_for_event(event_type, payload),
        )
        # The hash covers id and timestamp, so both must be settled BEFORE
        # chaining — SQLAlchemy would otherwise assign them at flush time and
        # the stored hash would not match the stored row.
        if event.id is None:
            event.id = str(uuid.uuid4())
        if event.timestamp is None:
            event.timestamp = datetime.utcnow()
        append_to_chain(s, event)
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
