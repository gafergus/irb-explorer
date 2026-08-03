"""record_event maintains the chain, including under concurrency.

The concurrency test is the one that earns the head-row lock: without it two
threads read the same tail and FORK the chain, which verification would then
report as corruption forever.
"""

from __future__ import annotations

import threading
from pathlib import Path

from sqlalchemy import select

from audit.chain import GENESIS_HASH, verify_chain
from audit.log import record_event
from db.models import AuditChainHead, AuditEvent
from db.session import SessionLocal


def _events() -> list[AuditEvent]:
    with SessionLocal() as s:
        return list(
            s.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars()
        )


def test_first_event_chains_from_genesis():
    record_event(event_type="study.created", payload={"a": 1})
    rows = _events()
    assert rows[0].prev_hash == GENESIS_HASH
    assert rows[0].seq == 1
    assert len(rows[0].row_hash) == 64


def test_second_event_chains_from_the_first():
    record_event(event_type="study.created", payload={"a": 1})
    record_event(event_type="study.closed", payload={"a": 2})
    rows = _events()
    assert rows[1].prev_hash == rows[0].row_hash
    assert rows[1].seq == 2


def test_head_tracks_the_latest_row():
    record_event(event_type="study.created", payload={})
    record_event(event_type="study.closed", payload={})
    rows = _events()
    with SessionLocal() as s:
        head = s.get(AuditChainHead, 1)
    assert head.head_hash == rows[-1].row_hash
    assert head.seq == rows[-1].seq


def test_concurrent_writers_do_not_fork_the_chain():
    """20 threads, 20 rows, one unbroken chain."""
    def worker(n: int) -> None:
        record_event(event_type="llm.call", payload={"n": n})

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    rows = _events()
    assert len(rows) == 20
    assert [r.seq for r in rows] == list(range(1, 21))
    prev = GENESIS_HASH
    for row in rows:
        assert row.prev_hash == prev, f"chain forked at seq={row.seq}"
        prev = row.row_hash


def test_a_reused_session_does_not_chain_off_a_stale_head():
    """The head lock is worthless if the SELECT that follows it reads cache.

    Sessions are built with ``expire_on_commit=False`` (db/session.py), so a
    session that has already loaded AuditChainHead keeps an UNEXPIRED copy
    across its own commits. Without ``populate_existing()`` on lock_head's
    SELECT, the ORM returns that cached instance and never reads the row the
    UPDATE (SQLite) / SELECT ... FOR UPDATE (Postgres) just locked: the lock
    is taken and then ignored, and the next event chains off a stale
    head_hash/seq.

    The sequence below is the reviewer's: a long-lived session writes, commits,
    ANOTHER writer advances the chain, then the first session writes again.
    Before the fix this raised
    ``sqlite3.IntegrityError: UNIQUE constraint failed: audit_events.seq``.

    ``head`` is held in a local deliberately. The Session identity map is
    WEAK, so without a strong reference the cached head is simply garbage
    collected and the stale read cannot be observed — which is exactly why
    today's call shapes happen not to trip this. Whether the chain's total
    order survives must not depend on which objects a caller happens to keep
    alive.
    """
    with SessionLocal() as s:
        head = s.execute(
            select(AuditChainHead).where(AuditChainHead.id == 1)
        ).scalar_one()
        record_event(event_type="study.created", payload={"a": 1}, session=s)
        s.commit()

        record_event(event_type="llm.call", payload={"b": 2})  # other writer

        record_event(event_type="study.closed", payload={"c": 3}, session=s)
        s.commit()
        assert head is not None  # keep the cached instance alive to here

    rows = _events()
    assert [r.seq for r in rows] == [1, 2, 3]
    with SessionLocal() as s:
        assert verify_chain(s).ok


def test_rollback_leaves_the_head_untouched():
    record_event(event_type="study.created", payload={})
    with SessionLocal() as s:
        before = s.get(AuditChainHead, 1).head_hash

    with SessionLocal() as s:
        record_event(event_type="study.closed", payload={}, session=s)
        s.rollback()

    with SessionLocal() as s:
        assert s.get(AuditChainHead, 1).head_hash == before
        assert len(list(s.execute(select(AuditEvent)).scalars())) == 1


def test_record_event_is_the_only_writer_in_src():
    """No production code may construct AuditEvent directly.

    A direct construction bypasses chaining and lands a row with NULL
    seq/prev_hash/row_hash, which makes verify_chain report tampering that
    never happened. src/api/studies.py had six such sites before the chain
    landed; this test is why they cannot come back.

    Tests are exempt: fixtures legitimately insert synthetic audit rows.
    """
    src = Path(__file__).resolve().parents[2] / "src"
    offenders: list[str] = []
    for path in src.rglob("*.py"):
        if path.name == "log.py" and path.parent.name == "audit":
            continue  # the one sanctioned writer
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            if "AuditEvent(" in line and "class AuditEvent" not in line:
                offenders.append(f"{path.relative_to(src)}:{lineno}")
    assert not offenders, (
        "AuditEvent constructed outside audit/log.py — these rows would be "
        f"unchained: {offenders}"
    )
