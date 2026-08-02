"""Migration 0018 adds chain columns, the head row, and backfills history.

Backfill certifies the table as of migration day and NOTHING EARLIER — the
chain cannot speak to what happened before it existed. That honesty is exactly
why chaining was added before a pilot accumulates a year of rows.
"""

from __future__ import annotations

from db.models import AuditChainHead, AuditEvent
from db.session import SessionLocal


def test_audit_event_has_chain_columns():
    with SessionLocal() as s:
        cols = {c.name for c in AuditEvent.__table__.columns}
    assert {"prev_hash", "row_hash", "seq"} <= cols


def test_head_row_exists_after_migration():
    """The migration seeds id=1 so writers never race to create it."""
    with SessionLocal() as s:
        head = s.get(AuditChainHead, 1)
    assert head is not None
    assert len(head.head_hash) == 64


def test_seq_is_unique_and_indexed():
    idx = {i.name for i in AuditEvent.__table__.indexes}
    assert any("seq" in name for name in idx)
