"""Hash chaining for the audit trail — tamper-evidence.

Each row hashes its predecessor, so altering or deleting any row breaks every
hash after it. See docs/superpowers/specs/2026-08-02-audit-admin-screen-design.md §6.

WHAT THIS DOES AND DOES NOT BUY: chaining detects modification and deletion.
It does NOT stop tampering — anyone with database write access can rewrite rows
AND recompute the chain, and it verifies clean. The witness that makes this
evidence is the chain head embedded in every export (see audit/export.py): an
auditor holding an older export can show the head no longer matches.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from db.models import AuditChainHead, AuditEvent

GENESIS_HASH = "0" * 64


def canonical_payload(payload: dict | None) -> str:
    """Deterministic JSON for hashing.

    ``sort_keys`` because Python dict ordering is an implementation detail, not
    a stability guarantee across processes; fixed separators because whitespace
    would otherwise differ between json versions. ``default=str`` so a stray
    datetime in a payload cannot raise inside a write path.
    """
    return json.dumps(
        payload or {}, sort_keys=True, separators=(",", ":"), default=str
    )


def compute_row_hash(
    *,
    prev_hash: str,
    event_id: str,
    timestamp: datetime,
    user_id: str | None,
    user_id_fk: str | None,
    submission_id: str | None,
    event_type: str,
    payload: dict | None,
) -> str:
    """SHA-256 over the row's canonical serialization, chained to ``prev_hash``.

    The timestamp is normalised to naive microsecond ISO-8601: SQLite stores
    naive datetimes, callers sometimes pass aware ones, and the two must agree
    or the chain breaks on a round-trip.
    """
    stamp = timestamp.replace(tzinfo=None).isoformat(timespec="microseconds")
    material = "\n".join(
        [
            prev_hash,
            event_id,
            stamp,
            user_id or "",
            user_id_fk or "",
            submission_id or "",
            event_type,
            canonical_payload(payload),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def lock_head(session: Session) -> AuditChainHead:
    """Take the chain's write lock and return the head row.

    Every audit writer contends on this ONE row; that contention is what gives
    the chain a total order.

    On SQLite the UPDATE is issued FIRST, deliberately: SQLite upgrades a read
    transaction to a write transaction only if no other writer got there first,
    so a read-then-update sequence can deadlock under contention. Writing first
    acquires the lock up front, and busy_timeout (Task 1) makes rivals wait.
    Postgres uses SELECT ... FOR UPDATE, which is the direct equivalent.
    """
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        session.execute(
            update(AuditChainHead)
            .where(AuditChainHead.id == 1)
            .values(id=1)  # no-op write: acquires the write lock
        )
        stmt = select(AuditChainHead).where(AuditChainHead.id == 1)
    else:
        stmt = select(AuditChainHead).where(AuditChainHead.id == 1).with_for_update()

    head = session.execute(stmt).scalar_one_or_none()
    if head is None:
        # Only reachable on a DB predating migration 0018's seed row.
        head = AuditChainHead(id=1, head_hash=GENESIS_HASH, seq=0)
        session.add(head)
        session.flush()
    return head


def append_to_chain(session: Session, event: AuditEvent) -> None:
    """Stamp ``event`` with its chain fields and advance the head.

    Caller owns the commit. With a caller-supplied session the head update and
    the event insert are in the SAME transaction, so a rollback reverts both
    and the chain stays intact.
    """
    head = lock_head(session)
    event.seq = head.seq + 1
    event.prev_hash = head.head_hash
    event.row_hash = compute_row_hash(
        prev_hash=head.head_hash,
        event_id=event.id,
        timestamp=event.timestamp,
        user_id=event.user_id,
        user_id_fk=event.user_id_fk,
        submission_id=event.submission_id,
        event_type=event.event_type,
        payload=event.payload,
    )
    head.head_hash = event.row_hash
    head.seq = event.seq
    head.updated_at = datetime.utcnow()
