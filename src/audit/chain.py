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

    ``populate_existing()`` is load-bearing on BOTH branches, not a style
    choice. Sessions are created with ``expire_on_commit=False`` (see
    db/session.py), so a session that already loaded the head keeps an
    UNEXPIRED instance across its own commits. Without populate_existing the
    ORM would hand that cached instance straight back and never read the row
    the lock was just taken on — the lock is acquired and then ignored, and
    the next event chains off a stale head_hash/seq. That fails loudly
    (UNIQUE constraint on audit_events.seq) rather than forking silently, but
    a unique index is a backstop, not the defence. See
    tests/audit/test_chain_writes.py::
    test_a_reused_session_does_not_chain_off_a_stale_head.
    """
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        session.execute(
            update(AuditChainHead)
            .where(AuditChainHead.id == 1)
            .values(id=1)  # no-op write: acquires the write lock
        )
        stmt = (
            select(AuditChainHead)
            .where(AuditChainHead.id == 1)
            .execution_options(populate_existing=True)
        )
    else:
        # OPEN-PG: this branch is written and reviewed but has NEVER EXECUTED.
        # tests/conftest.py's isolated_database fixture stands up SQLite only,
        # so nothing in CI reaches it, and the concurrency test that earns this
        # whole function runs against the sibling branch. Treat it as ready,
        # not as proven. Minimum credible coverage before a Postgres deploy: a
        # postgres service in CI running tests/audit/ plus
        # test_concurrent_writers_do_not_fork_the_chain.
        stmt = (
            select(AuditChainHead)
            .where(AuditChainHead.id == 1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    head = session.execute(stmt).scalar_one_or_none()
    if head is None:
        # Only reachable on a DB predating migration 0018's seed row.
        # OPEN-PG: on Postgres this INSERT is unsynchronised — two writers
        # racing here would both try id=1. Harmless today because migration
        # 0018 seeds the row, so this path is unreachable on any migrated DB.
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


from pydantic import BaseModel


class ChainReport(BaseModel):
    """Result of walking the chain. ``ok`` false means investigate, not halt."""

    ok: bool
    rows_checked: int
    first_divergent_id: str | None = None
    first_divergent_at: datetime | None = None
    head_hash: str
    seq: int


def verify_chain(session: Session, *, chunk: int = 1000) -> ChainReport:
    """Recompute every row hash in ``seq`` order and report the first break.

    Linear and cheap — seconds for 50k rows. Stops reporting at the FIRST
    divergence because everything after it is necessarily broken too; naming
    one row is actionable, naming 40,000 is not.

    STREAMED, with the same ``yield_per`` discipline as query.iter_events, and
    for the same reason: build_manifest calls this before EVERY export, so an
    unbuffered walk here would materialise the whole audit table ahead of a
    CSV/JSONL body whose entire point is that it never does (~110 MB at the
    50k rows the spec sizes against — the memory ceiling in a PyInstaller
    desktop bundle). The result is closed explicitly before the head lookup so
    the early-return-on-divergence path does not leave a partially-consumed
    server-side cursor open across another statement on the same connection.
    """
    result = session.execute(
        select(AuditEvent)
        # ORDER BY seq assumes every row HAS a seq — see the note in
        # audit/query.py; verify_chain is itself the detector for a row that
        # does not (its NULL row_hash cannot match any recomputed digest).
        .order_by(AuditEvent.seq).execution_options(yield_per=chunk)
    )

    prev = GENESIS_HASH
    checked = 0
    divergent: AuditEvent | None = None
    for row in result.scalars():
        checked += 1
        expected = compute_row_hash(
            prev_hash=prev,
            event_id=row.id,
            timestamp=row.timestamp,
            user_id=row.user_id,
            user_id_fk=row.user_id_fk,
            submission_id=row.submission_id,
            event_type=row.event_type,
            payload=row.payload,
        )
        if expected != row.row_hash or row.prev_hash != prev:
            divergent = row
            break
        prev = row.row_hash
    result.close()

    if divergent is not None:
        head = session.get(AuditChainHead, 1)
        return ChainReport(
            ok=False,
            rows_checked=checked,
            first_divergent_id=divergent.id,
            first_divergent_at=divergent.timestamp,
            head_hash=head.head_hash if head else GENESIS_HASH,
            seq=head.seq if head else 0,
        )

    head = session.get(AuditChainHead, 1)
    stored_head = head.head_hash if head else GENESIS_HASH
    # A deleted TAIL row leaves every surviving row self-consistent, so the
    # only evidence is the head pointing somewhere the table no longer reaches.
    ok = stored_head == prev
    return ChainReport(
        ok=ok,
        rows_checked=checked,
        first_divergent_id=None if ok else "tail",
        head_hash=stored_head,
        seq=head.seq if head else 0,
    )
