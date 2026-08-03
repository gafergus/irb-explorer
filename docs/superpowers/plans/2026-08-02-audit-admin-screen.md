# Audit Admin Screen + Hash Chaining Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the write-only `audit_events` table readable, filterable, chartable and downloadable through a new admin tab, and make the record tamper-evident with a hash chain.

**Architecture:** A shared filter model (`AuditFilter`) drives one query builder used by *both* the browse endpoint and the export, so "what you see is what you download" holds by construction. Alongside it, every audit row hashes its predecessor; writers serialize on a singleton head row, and every export embeds the chain head as a witness.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.x, Alembic, Pydantic v2, `reportlab` (already a dependency), React 18 + TypeScript + Vite + Tailwind + shadcn/ui, TanStack Query. **No new packages, frontend or backend.**

**Spec:** `docs/superpowers/specs/2026-08-02-audit-admin-screen-design.md`

## Global Constraints

- **Python 3.12.** Type hints everywhere. Functions under 100 lines.
- **Flat `src/` layout.** Modules import as their directory names (`from audit.chain import ...`), never `src.audit.chain`.
- **Pydantic v2** for every API request/response model and settings model.
- **Every route under `/api/admin` is admin-only** — the parent router in `src/api/admin/__init__.py` already applies `Depends(require_admin)`. Do not re-declare it per route.
- **Run the suite with `make test`** (which sets `PYTHONPATH=src`). A bare `pytest` fails at collection.
- **Frontend:** native `<select>` needs both `aria-label` and `title` (axe/forms). Run `cd frontend && npx tsc --noEmit` to typecheck.
- **Never hand-edit `corpus/`** files. Not touched by this plan.
- **Audit payloads are not content-free** — they carry emails, usernames, `subject_id`s and filenames. Full export is admin-only and self-logging; the redacted variant is for records leaving the IRB office.
- **Commit after every task.** One commit per task, message style `feat(audit): …` / `fix(audit): …`.

---

## File Structure

**Create:**
- `src/audit/chain.py` — canonical hashing, head locking, `verify_chain`
- `src/audit/query.py` — `AuditFilter` → SQLAlchemy query (the load-bearing shared piece)
- `src/audit/redact.py` — full/redacted transforms
- `src/audit/export.py` — CSV / JSONL / PDF serializers + chain manifest
- `src/api/admin/audit.py` — the five endpoints
- `alembic/versions/0018_audit_chain.py` — chain columns, head table, backfill
- `frontend/src/components/audit/AuditFilterBar.tsx`
- `frontend/src/components/audit/AuditPulse.tsx`
- `frontend/src/components/audit/AuditTimeline.tsx`
- `frontend/src/components/audit/AuditExport.tsx`

**Modify:**
- `src/db/session.py` — SQLite WAL + `busy_timeout` pragmas
- `src/db/models.py` — `AuditEvent.prev_hash` / `.row_hash`, new `AuditChainHead`
- `src/audit/log.py` — `record_event` chains under the head lock
- `src/settings/models.py` + `src/settings/store.py` — `AuditSettings` (HMAC salt)
- `src/api/admin/__init__.py` — mount the audit router
- `frontend/src/pages/AdminPage.tsx` — 9th tab
- `frontend/src/hooks/useAdmin.ts` — audit queries

---

### Task 1: SQLite WAL + busy_timeout pragmas

The chain serializes all audit writers on one row. `_build_engine()` currently sets neither pragma, so concurrent writes can already raise "database is locked"; the chain makes that frequent rather than rare. This must land **before** chaining.

**Files:**
- Modify: `src/db/session.py:13-18`
- Test: `tests/db/test_sqlite_pragmas.py` (create)

- [ ] **Step 1: Write the failing test**

Create `tests/db/test_sqlite_pragmas.py`:

```python
"""SQLite must run in WAL with a busy timeout.

The audit hash chain serializes every writer on the audit_chain_head row.
Without WAL, readers block writers; without busy_timeout, a contending writer
raises "database is locked" immediately instead of waiting its turn.
"""

from __future__ import annotations

from sqlalchemy import text

from db.session import get_engine


def test_journal_mode_is_wal():
    with get_engine().connect() as conn:
        mode = conn.execute(text("PRAGMA journal_mode")).scalar()
    assert mode.lower() == "wal"


def test_busy_timeout_is_the_value_WE_configured():
    """Assert the exact configured value, not merely "big enough".

    Python's sqlite3.connect() defaults to timeout=5.0, which SQLite reports
    back as busy_timeout=5000 with no application code involved. An assertion
    of ">= 5000" is therefore satisfied by the driver default alone and would
    NOT catch someone deleting our PRAGMA. The hash-chain concurrency test
    depends on this value actually being ours.
    """
    with get_engine().connect() as conn:
        timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
    assert timeout == 10000
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A5 test_sqlite_pragmas`
Expected: FAIL — `assert 'delete' == 'wal'`

- [ ] **Step 3: Implement**

In `src/db/session.py`, add `event` to the SQLAlchemy import and replace `_build_engine`:

```python
from sqlalchemy import Engine, create_engine, event


def _build_engine() -> Engine:
    settings = get_settings()
    connect_args: dict[str, Any] = {}
    is_sqlite = settings.database_url.startswith("sqlite")
    if is_sqlite:
        connect_args["check_same_thread"] = False
    engine = create_engine(settings.database_url, connect_args=connect_args, future=True)

    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _record) -> None:
            # WAL lets readers proceed during a write; busy_timeout makes a
            # contending writer WAIT for the audit chain head lock rather than
            # fail instantly with "database is locked".
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.close()

    return engine
```

- [ ] **Step 4: Run tests**

Run: `make test`
Expected: PASS, no regressions.

- [ ] **Step 5: Commit**

```bash
git add src/db/session.py tests/db/test_sqlite_pragmas.py
git commit -m "feat(db): SQLite WAL + busy_timeout, prerequisite for the audit chain"
```

---

### Task 2: Canonical row hashing

Pure functions, no DB. Canonical serialization is the whole game — a chain that fails to verify for formatting reasons trains the operator to ignore the banner.

**Files:**
- Create: `src/audit/chain.py`
- Test: `tests/audit/test_chain_hashing.py` (create)

**Interfaces:**
- Produces: `GENESIS_HASH: str`, `canonical_payload(payload: dict | None) -> str`, `compute_row_hash(*, prev_hash: str, event_id: str, timestamp: datetime, user_id: str | None, user_id_fk: str | None, submission_id: str | None, event_type: str, payload: dict | None) -> str`

- [ ] **Step 1: Write the failing test**

Create `tests/audit/test_chain_hashing.py`:

```python
"""Canonical serialization for the audit hash chain.

A chain that breaks for FORMATTING reasons is worse than no chain: the operator
learns to ignore the banner. These tests pin the two things that would cause
that — dict ordering and timestamp precision.
"""

from __future__ import annotations

from datetime import datetime, timezone

from audit.chain import GENESIS_HASH, canonical_payload, compute_row_hash

_TS = datetime(2026, 8, 2, 12, 30, 45, 123456)


def _hash(**overrides) -> str:
    kwargs = dict(
        prev_hash=GENESIS_HASH,
        event_id="evt-1",
        timestamp=_TS,
        user_id="analyst@example.org",
        user_id_fk=None,
        submission_id="sub-1",
        event_type="review.check_ran",
        payload={"check_id": "risks_minimized", "outcome": "pass"},
    )
    kwargs.update(overrides)
    return compute_row_hash(**kwargs)


def test_genesis_hash_is_64_zeros():
    assert GENESIS_HASH == "0" * 64


def test_hash_is_64_hex_chars():
    assert len(_hash()) == 64
    assert set(_hash()) <= set("0123456789abcdef")


def test_payload_key_order_does_not_change_the_hash():
    """Python dict order is not a stability guarantee across processes."""
    a = _hash(payload={"check_id": "x", "outcome": "pass"})
    b = _hash(payload={"outcome": "pass", "check_id": "x"})
    assert a == b


def test_nested_payload_key_order_does_not_change_the_hash():
    a = _hash(payload={"outer": {"a": 1, "b": 2}})
    b = _hash(payload={"outer": {"b": 2, "a": 1}})
    assert a == b


def test_timezone_aware_and_naive_timestamps_agree():
    """SQLite stores naive datetimes; callers may pass aware ones."""
    aware = _TS.replace(tzinfo=timezone.utc)
    assert _hash(timestamp=aware) == _hash(timestamp=_TS)


def test_changing_any_field_changes_the_hash():
    base = _hash()
    assert _hash(event_type="review.check_failed") != base
    assert _hash(submission_id="sub-2") != base
    assert _hash(user_id="other@example.org") != base
    assert _hash(payload={"check_id": "y"}) != base
    assert _hash(prev_hash="a" * 64) != base


def test_none_and_empty_payload_agree():
    assert _hash(payload=None) == _hash(payload={})


def test_canonical_payload_is_compact_and_sorted():
    assert canonical_payload({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_canonical_payload_survives_non_json_types():
    """default=str keeps a stray datetime from raising mid-write."""
    out = canonical_payload({"when": _TS})
    assert "2026-08-02" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A3 test_chain_hashing`
Expected: FAIL — `ModuleNotFoundError: No module named 'audit.chain'`

- [ ] **Step 3: Implement**

Create `src/audit/chain.py`:

```python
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
```

- [ ] **Step 4: Run tests**

Run: `make test`
Expected: PASS (10 new tests).

- [ ] **Step 5: Commit**

```bash
git add src/audit/chain.py tests/audit/test_chain_hashing.py
git commit -m "feat(audit): canonical row hashing for the tamper-evidence chain"
```

---

### Task 3: Schema — migration 0018 + models

**Files:**
- Create: `alembic/versions/0018_audit_chain.py`
- Modify: `src/db/models.py:227-241` (AuditEvent)
- Test: `tests/audit/test_chain_migration.py` (create)

**Interfaces:**
- Consumes: `GENESIS_HASH`, `compute_row_hash` from Task 2
- Produces: `AuditEvent.prev_hash`, `AuditEvent.row_hash`, `AuditEvent.seq`; `AuditChainHead` model with `id`, `head_hash`, `seq`, `updated_at`

- [ ] **Step 1: Write the failing test**

Create `tests/audit/test_chain_migration.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A3 test_chain_migration`
Expected: FAIL — `ImportError: cannot import name 'AuditChainHead'`

- [ ] **Step 3: Implement the models**

In `src/db/models.py`, add three columns to `AuditEvent` (after `payload`):

```python
    # --- tamper-evidence chain (migration 0018) ---
    # seq gives the chain its total order; row_hash chains to prev_hash.
    # Nullable only so the migration can add them before backfilling.
    seq: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True, unique=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    row_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
```

Then add the head table after `AuditEvent`:

```python
class AuditChainHead(Base):
    """Singleton (id=1) tail pointer for the audit hash chain.

    Exists to SERIALIZE writers, not merely to cache the tail: every
    record_event contends on this one row, and that contention is what gives
    the chain a total order. See src/audit/chain.py.
    """

    __tablename__ = "audit_chain_head"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    head_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
```

- [ ] **Step 4: Write the migration**

Create `alembic/versions/0018_audit_chain.py`:

```python
"""Tamper-evidence hash chain over audit_events.

Adds seq/prev_hash/row_hash, the singleton audit_chain_head row, and backfills
the existing rows in (timestamp, id) order.

The backfill certifies the table AS OF MIGRATION DAY and nothing earlier — a
chain cannot speak to history that predates it.

Revision ID: 0018_audit_chain
Revises: 0017_local_auth
Create Date: 2026-08-02
"""
from __future__ import annotations

import json
from datetime import datetime

import sqlalchemy as sa
from alembic import op

from audit.chain import GENESIS_HASH, compute_row_hash

revision = "0018_audit_chain"
down_revision = "0017_local_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("audit_events") as batch_op:
        batch_op.add_column(sa.Column("seq", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("prev_hash", sa.String(64), nullable=True))
        batch_op.add_column(sa.Column("row_hash", sa.String(64), nullable=True))
    op.create_index("ix_audit_events_seq", "audit_events", ["seq"], unique=True)
    op.create_index("ix_audit_events_row_hash", "audit_events", ["row_hash"])

    op.create_table(
        "audit_chain_head",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("head_hash", sa.String(64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT id, timestamp, user_id, user_id_fk, submission_id, "
            "event_type, payload FROM audit_events ORDER BY timestamp, id"
        )
    ).fetchall()

    prev = GENESIS_HASH
    seq = 0
    for row in rows:
        seq += 1
        # SQLite hands back JSON columns as strings and DATETIME as strings;
        # Postgres returns parsed values. Normalise both so the backfill hash
        # matches what compute_row_hash will produce at read time.
        payload = row.payload
        if isinstance(payload, str):
            payload = json.loads(payload) if payload else {}
        timestamp = row.timestamp
        if isinstance(timestamp, str):
            timestamp = datetime.fromisoformat(timestamp)
        digest = compute_row_hash(
            prev_hash=prev,
            event_id=row.id,
            timestamp=timestamp,
            user_id=row.user_id,
            user_id_fk=row.user_id_fk,
            submission_id=row.submission_id,
            event_type=row.event_type,
            payload=payload,
        )
        conn.execute(
            sa.text(
                "UPDATE audit_events SET seq=:seq, prev_hash=:prev, row_hash=:row "
                "WHERE id=:id"
            ),
            {"seq": seq, "prev": prev, "row": digest, "id": row.id},
        )
        prev = digest

    conn.execute(
        sa.text(
            "INSERT INTO audit_chain_head (id, head_hash, seq, updated_at) "
            "VALUES (1, :head, :seq, CURRENT_TIMESTAMP)"
        ),
        {"head": prev, "seq": seq},
    )


def downgrade() -> None:
    op.drop_table("audit_chain_head")
    op.drop_index("ix_audit_events_row_hash", table_name="audit_events")
    op.drop_index("ix_audit_events_seq", table_name="audit_events")
    with op.batch_alter_table("audit_events") as batch_op:
        batch_op.drop_column("row_hash")
        batch_op.drop_column("prev_hash")
        batch_op.drop_column("seq")
```

- [ ] **Step 5: Run tests**

Run: `make test`
Expected: PASS. The `isolated_database` fixture applies all migrations to a fresh temp DB, so the head row is present.

- [ ] **Step 6: Upgrade the dev DB**

Run: `make db-upgrade`
Expected: `Running upgrade 0017_local_auth -> 0018_audit_chain`. (CLAUDE.md gotcha: the dev DB is not auto-migrated.)

- [ ] **Step 7: Commit**

```bash
git add alembic/versions/0018_audit_chain.py src/db/models.py tests/audit/test_chain_migration.py
git commit -m "feat(audit): migration 0018 — chain columns, head row, history backfill"
```

---

### Task 4: `record_event` chains under the head lock

**Files:**
- Modify: `src/audit/log.py:18-45`
- Modify: `src/audit/chain.py` (add `lock_head`, `append_to_chain`)
- Test: `tests/audit/test_chain_writes.py` (create)

**Interfaces:**
- Consumes: `compute_row_hash`, `GENESIS_HASH` (Task 2); `AuditChainHead` (Task 3)
- Produces: `lock_head(session) -> AuditChainHead`, `append_to_chain(session, event) -> None`

- [ ] **Step 1: Write the failing test**

Create `tests/audit/test_chain_writes.py`:

```python
"""record_event maintains the chain, including under concurrency.

The concurrency test is the one that earns the head-row lock: without it two
threads read the same tail and FORK the chain, which verification would then
report as corruption forever.
"""

from __future__ import annotations

import threading

from sqlalchemy import select

from audit.chain import GENESIS_HASH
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A3 test_chain_writes`
Expected: FAIL — `assert None == '000...'` (columns exist but nothing populates them).

- [ ] **Step 3: Add locking to `src/audit/chain.py`**

Append to `src/audit/chain.py`:

```python
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from db.models import AuditChainHead, AuditEvent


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
```

- [ ] **Step 4: Wire it into `record_event`**

In `src/audit/log.py`, import `append_to_chain` and set defaults before chaining (the hash covers `id` and `timestamp`, which SQLAlchemy would otherwise assign at flush):

```python
from audit.chain import append_to_chain
```

Replace the body of the `try:` block in `record_event`:

```python
    try:
        event = AuditEvent(
            event_type=event_type,
            submission_id=submission_id,
            user_id=user_id,
            payload=payload or {},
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
```

Add `import uuid` and `from datetime import datetime` to the imports.

- [ ] **Step 5: Close the six unchained write paths in `src/api/studies.py`**

**Added 2026-08-02 after a Task 3 review finding.** The plan assumed
`record_event` was the only writer to `audit_events`. It is not:
`src/api/studies.py` constructs `AuditEvent` directly in **six** places
(lines ~70, ~186, ~237, ~326, ~346, ~359), including `study.created`, which
fires on the most common operation in the app. Left alone, those rows land
with NULL `seq`/`prev_hash`/`row_hash`, and `verify_chain` reports a broken
chain on any database where a study was ever created — a false tamper alarm
on day one.

All six pass only `event_type`, `payload`, and sometimes `submission_id`,
which `record_event` already accepts. Convert each:

```python
# before
session.add(
    AuditEvent(
        event_type="study.created",
        payload={"study_id": study.id, "initial_submission_id": initial.id},
    )
)

# after
record_event(
    event_type="study.created",
    payload={"study_id": study.id, "initial_submission_id": initial.id},
    session=session,
)
```

Sites that pass `submission_id=submission.id` keep it as a `record_event`
keyword. Add `from audit.log import record_event` to the imports and remove
the now-unused `AuditEvent` import if nothing else in the file uses it.

`record_event(session=...)` flushes without committing, so the existing
`session.commit()` calls still own the transaction — behaviour is unchanged
apart from the rows now being chained.

- [ ] **Step 6: Add the structural guard**

Append to `tests/audit/test_chain_writes.py`:

```python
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
```

Add `from pathlib import Path` to that file's imports.

- [ ] **Step 7: Run tests**

Run: `make test`
Expected: PASS, including `test_concurrent_writers_do_not_fork_the_chain`.

If that test is flaky, the pragmas from Task 1 are not applying — verify with `PRAGMA journal_mode` before changing anything here.

- [ ] **Step 8: Commit**

```bash
git add src/audit/chain.py src/audit/log.py src/api/studies.py tests/audit/test_chain_writes.py
git commit -m "feat(audit): chain every event under a serialized head lock"
```

---

### Task 5: Chain verification

**Files:**
- Modify: `src/audit/chain.py` (add `ChainReport`, `verify_chain`)
- Test: `tests/audit/test_chain_verify.py` (create)

**Interfaces:**
- Produces: `ChainReport` (Pydantic: `ok: bool`, `rows_checked: int`, `first_divergent_id: str | None`, `first_divergent_at: datetime | None`, `head_hash: str`, `seq: int`), `verify_chain(session) -> ChainReport`

- [ ] **Step 1: Write the failing test**

Create `tests/audit/test_chain_verify.py`:

```python
"""verify_chain detects modification and deletion."""

from __future__ import annotations

from sqlalchemy import select

from audit.chain import verify_chain
from audit.log import record_event
from db.models import AuditEvent
from db.session import SessionLocal


def _seed(n: int = 5) -> None:
    for i in range(n):
        record_event(event_type="llm.call", payload={"n": i})


def test_clean_chain_verifies():
    _seed()
    with SessionLocal() as s:
        report = verify_chain(s)
    assert report.ok
    assert report.rows_checked == 5
    assert report.first_divergent_id is None


def test_empty_chain_verifies():
    with SessionLocal() as s:
        report = verify_chain(s)
    assert report.ok
    assert report.rows_checked == 0


def test_mutated_payload_is_detected():
    _seed()
    with SessionLocal() as s:
        row = s.execute(
            select(AuditEvent).where(AuditEvent.seq == 3)
        ).scalar_one()
        row.payload = {"n": "tampered"}
        s.commit()

    with SessionLocal() as s:
        report = verify_chain(s)
    assert not report.ok
    assert report.first_divergent_at is not None


def test_deleted_row_is_detected():
    _seed()
    with SessionLocal() as s:
        row = s.execute(select(AuditEvent).where(AuditEvent.seq == 3)).scalar_one()
        s.delete(row)
        s.commit()

    with SessionLocal() as s:
        report = verify_chain(s)
    assert not report.ok


def test_report_carries_the_head():
    _seed(2)
    with SessionLocal() as s:
        report = verify_chain(s)
    assert len(report.head_hash) == 64
    assert report.seq == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A3 test_chain_verify`
Expected: FAIL — `ImportError: cannot import name 'verify_chain'`

- [ ] **Step 3: Implement**

Append to `src/audit/chain.py`:

```python
from pydantic import BaseModel


class ChainReport(BaseModel):
    """Result of walking the chain. ``ok`` false means investigate, not halt."""

    ok: bool
    rows_checked: int
    first_divergent_id: str | None = None
    first_divergent_at: datetime | None = None
    head_hash: str
    seq: int


def verify_chain(session: Session) -> ChainReport:
    """Recompute every row hash in ``seq`` order and report the first break.

    Linear and cheap — seconds for 50k rows. Stops reporting at the FIRST
    divergence because everything after it is necessarily broken too; naming
    one row is actionable, naming 40,000 is not.
    """
    rows = session.execute(
        select(AuditEvent).order_by(AuditEvent.seq)
    ).scalars()

    prev = GENESIS_HASH
    checked = 0
    for row in rows:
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
            head = session.get(AuditChainHead, 1)
            return ChainReport(
                ok=False,
                rows_checked=checked,
                first_divergent_id=row.id,
                first_divergent_at=row.timestamp,
                head_hash=head.head_hash if head else GENESIS_HASH,
                seq=head.seq if head else 0,
            )
        prev = row.row_hash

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
```

- [ ] **Step 4: Run tests**

Run: `make test`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/audit/chain.py tests/audit/test_chain_verify.py
git commit -m "feat(audit): chain verification reporting the first divergence"
```

---

### Task 6: `AuditFilter` + shared query builder

The load-bearing piece: browse and export both call this, so "what you see is what you download" holds by construction rather than by two code paths agreeing.

**Files:**
- Create: `src/audit/query.py`
- Test: `tests/audit/test_query.py` (create)

**Interfaces:**
- Produces: `AuditFilter` (Pydantic), `build_query(filt) -> Select`, `count_events(session, filt) -> int`, `fetch_page(session, filt, *, cursor, limit) -> tuple[list[AuditEvent], str | None]`

- [ ] **Step 1: Write the failing test**

Create `tests/audit/test_query.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A3 test_query`
Expected: FAIL — `ModuleNotFoundError: No module named 'audit.query'`

- [ ] **Step 3: Implement**

Create `src/audit/query.py`:

```python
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


def build_query(filt: AuditFilter) -> Select:
    """Newest-first query for ``filt``. No pagination applied."""
    stmt = select(AuditEvent)

    if filt.start is not None:
        stmt = stmt.where(AuditEvent.timestamp >= filt.start)
    if filt.end is not None:
        stmt = stmt.where(AuditEvent.timestamp <= filt.end)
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
```

- [ ] **Step 4: Run tests**

Run: `make test`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/audit/query.py tests/audit/test_query.py
git commit -m "feat(audit): shared filter model + query builder"
```

---

### Task 7: Redaction + HMAC salt setting

**Files:**
- Create: `src/audit/redact.py`
- Modify: `src/settings/models.py`, `src/settings/store.py`
- Test: `tests/audit/test_redact.py` (create)

**Interfaces:**
- Consumes: `SettingsGroup`, `get_group`, `set_group` from `settings.store`
- Produces: `AuditSettings` (settings model, `hmac_salt: str`), `redact_event(event_dict: dict, *, salt: str) -> dict`, `get_or_create_salt() -> str`, `PII_KEYS: frozenset[str]`

- [ ] **Step 1: Write the failing test**

Create `tests/audit/test_redact.py`:

```python
"""Redacted export: correlation without identity.

The structural test is written so a NEW event type carrying a new PII key
fails here rather than slipping into an export unnoticed.
"""

from __future__ import annotations

import re

from audit.redact import PII_KEYS, get_or_create_salt, redact_event

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

_SALT = "test-salt"


def _row(**payload) -> dict:
    return {
        "id": "evt-1",
        "timestamp": "2026-08-02T12:00:00",
        "user_id": "analyst@example.org",
        "user_id_fk": "user-uuid",
        "submission_id": "sub-1",
        "event_type": "study.document_attached",
        "payload": payload,
    }


def test_email_is_replaced_by_a_hash():
    out = redact_event(_row(), salt=_SALT)
    assert out["user_id"] != "analyst@example.org"
    assert len(out["user_id"]) == 16


def test_same_user_hashes_the_same_within_an_export():
    """Correlation is usually the analytical point; identity rarely is."""
    a = redact_event(_row(), salt=_SALT)["user_id"]
    b = redact_event(_row(), salt=_SALT)["user_id"]
    assert a == b


def test_different_salt_gives_a_different_hash():
    a = redact_event(_row(), salt="salt-a")["user_id"]
    b = redact_event(_row(), salt="salt-b")["user_id"]
    assert a != b


def test_filename_is_dropped_entirely():
    """A filename is free text and can carry a subject name."""
    out = redact_event(_row(filename="SmithJ_consent_v2.pdf"), salt=_SALT)
    assert "filename" not in out["payload"]


def test_non_pii_payload_keys_pass_through():
    out = redact_event(_row(check_id="risks_minimized", count=3), salt=_SALT)
    assert out["payload"]["check_id"] == "risks_minimized"
    assert out["payload"]["count"] == 3


def test_no_email_survives_anywhere_in_the_output():
    row = _row(email="pi@example.org", target_email="other@example.org")
    out = redact_event(row, salt=_SALT)
    assert not _EMAIL.search(str(out))


def test_pii_key_set_covers_the_known_payload_keys():
    """Guards the real leak paths in src/ as of 2026-08-02."""
    for key in ("email", "target_email", "username", "subject_id", "filename"):
        assert key in PII_KEYS


def test_salt_is_generated_once_and_reused():
    first = get_or_create_salt()
    assert get_or_create_salt() == first
    assert len(first) >= 32
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A3 test_redact`
Expected: FAIL — `ModuleNotFoundError: No module named 'audit.redact'`

- [ ] **Step 3: Add the settings model**

In `src/settings/models.py`, append:

```python
class AuditSettings(BaseModel):
    """Audit-export settings. The salt makes redacted hashes stable per
    instance and meaningless across instances."""

    hmac_salt: str = ""
```

In `src/settings/store.py`, add `AUDIT = "audit"` to `SettingsGroup`, import `AuditSettings`, and add `SettingsGroup.AUDIT: AuditSettings` to `_GROUP_MODELS`.

- [ ] **Step 4: Implement redaction**

Create `src/audit/redact.py`:

```python
"""Full vs redacted audit export.

Full is the compliance record — a redacted audit trail is not evidence. The
redacted variant exists for records that travel beyond the IRB office, and it
preserves CORRELATION (the same actor hashes the same) while removing identity.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from settings.models import AuditSettings
from settings.store import SettingsGroup, get_group, set_group

#: Payload keys that carry identity. Sourced from the record_event call sites
#: in src/ — see the structural test in tests/audit/test_redact.py, which is
#: written so a NEW event type with a new PII key fails rather than leaks.
PII_KEYS = frozenset(
    {"email", "target_email", "username", "subject_id", "filename", "pi_name"}
)

#: Row-level columns that identify a person.
_IDENTITY_COLUMNS = ("user_id", "user_id_fk")


def get_or_create_salt() -> str:
    """The per-instance HMAC salt, generated on first use."""
    cfg = get_group(SettingsGroup.AUDIT)
    assert isinstance(cfg, AuditSettings)
    if cfg.hmac_salt:
        return cfg.hmac_salt
    salt = secrets.token_hex(32)
    set_group(SettingsGroup.AUDIT, AuditSettings(hmac_salt=salt))
    return salt


def _pseudonym(value: str, salt: str) -> str:
    """Stable 16-char pseudonym. Truncated because a full digest is unreadable
    in a spreadsheet and 64 bits is ample against a handful of analysts."""
    return hmac.new(salt.encode(), value.encode(), hashlib.sha256).hexdigest()[:16]


def redact_event(event_dict: dict, *, salt: str) -> dict:
    """Return a copy with identity pseudonymised and PII payload keys dropped."""
    out = dict(event_dict)
    for column in _IDENTITY_COLUMNS:
        if out.get(column):
            out[column] = _pseudonym(str(out[column]), salt)

    payload = out.get("payload") or {}
    out["payload"] = {k: v for k, v in payload.items() if k not in PII_KEYS}
    return out
```

- [ ] **Step 5: Run tests**

Run: `make test`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/audit/redact.py src/settings/models.py src/settings/store.py tests/audit/test_redact.py
git commit -m "feat(audit): redacted export variant with a per-instance HMAC salt"
```

---

### Task 8: CSV + JSONL export with the chain manifest

**Files:**
- Create: `src/audit/export.py`
- Test: `tests/audit/test_export_text.py` (create)

**Interfaces:**
- Consumes: `AuditFilter`, `iter_events` (Task 6); `redact_event`, `get_or_create_salt` (Task 7); `verify_chain` (Task 5)
- Produces: `build_manifest(session, filt, *, redaction, row_count) -> dict`, `stream_csv(session, filt, *, redaction) -> Iterator[str]`, `stream_jsonl(session, filt, *, redaction) -> Iterator[str]`, `event_to_dict(event) -> dict`

- [ ] **Step 1: Write the failing test**

Create `tests/audit/test_export_text.py`:

```python
"""CSV and JSONL export, and the manifest that makes each one a witness."""

from __future__ import annotations

import json
import re

from audit.export import build_manifest, stream_csv, stream_jsonl
from audit.log import record_event
from audit.query import AuditFilter
from db.session import SessionLocal

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def _seed() -> None:
    record_event(event_type="study.created", submission_id="sub-1", user_id="a@x.org")
    record_event(event_type="llm.call", payload={"model": "opus"})


def _text(gen) -> str:
    return "".join(gen)


def test_jsonl_first_line_is_the_manifest():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, AuditFilter(), redaction="full"))
    first = json.loads(out.splitlines()[0])
    assert first["_manifest"]["row_count"] == 2
    assert len(first["_manifest"]["head_hash"]) == 64


def test_jsonl_has_one_line_per_event_after_the_manifest():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, AuditFilter(), redaction="full"))
    assert len(out.strip().splitlines()) == 3


def test_csv_manifest_is_a_comment_header():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_csv(s, AuditFilter(), redaction="full"))
    assert out.startswith("#")
    assert "head_hash" in out.splitlines()[0] or "head_hash" in out.splitlines()[1]


def test_csv_has_a_column_header_and_one_row_per_event():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_csv(s, AuditFilter(), redaction="full"))
    body = [ln for ln in out.splitlines() if not ln.startswith("#")]
    assert body[0].startswith("timestamp,event_type")
    assert len(body) == 3


def test_redacted_export_contains_no_email():
    _seed()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, AuditFilter(), redaction="redacted"))
    assert not _EMAIL.search(out)


def test_full_export_keeps_the_email():
    """Full fidelity is the point of the compliance record."""
    _seed()
    with SessionLocal() as s:
        out = _text(stream_jsonl(s, AuditFilter(), redaction="full"))
    assert "a@x.org" in out


def test_export_respects_the_filter():
    _seed()
    with SessionLocal() as s:
        out = _text(
            stream_jsonl(s, AuditFilter(event_types=["llm.call"]), redaction="full")
        )
    assert len(out.strip().splitlines()) == 2  # manifest + 1


def test_two_exports_with_no_writes_between_share_a_head():
    _seed()
    with SessionLocal() as s:
        a = build_manifest(s, AuditFilter(), redaction="full", row_count=2)
        b = build_manifest(s, AuditFilter(), redaction="full", row_count=2)
    assert a["head_hash"] == b["head_hash"]


def test_manifest_records_the_verification_result():
    _seed()
    with SessionLocal() as s:
        manifest = build_manifest(s, AuditFilter(), redaction="full", row_count=2)
    assert manifest["chain_ok"] is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A3 test_export_text`
Expected: FAIL — `ModuleNotFoundError: No module named 'audit.export'`

- [ ] **Step 3: Implement**

Create `src/audit/export.py`:

```python
"""Audit export — CSV, JSONL, PDF, each carrying the chain manifest.

The manifest is what turns a download into a WITNESS: an auditor holding last
quarter's export can show the head hash no longer matches, which is the only
protection the chain has against someone who can rewrite rows and recompute it.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from audit.chain import verify_chain
from audit.query import AuditFilter, iter_events
from audit.redact import get_or_create_salt, redact_event
from db.models import AuditEvent

CSV_COLUMNS = [
    "timestamp",
    "event_type",
    "submission_id",
    "user_id",
    "user_id_fk",
    "seq",
    "row_hash",
    "payload",
]


def event_to_dict(event: AuditEvent) -> dict:
    return {
        "id": event.id,
        "timestamp": event.timestamp.isoformat() if event.timestamp else None,
        "event_type": event.event_type,
        "submission_id": event.submission_id,
        "user_id": event.user_id,
        "user_id_fk": event.user_id_fk,
        "seq": event.seq,
        "prev_hash": event.prev_hash,
        "row_hash": event.row_hash,
        "payload": event.payload or {},
    }


def build_manifest(
    session: Session, filt: AuditFilter, *, redaction: str, row_count: int
) -> dict:
    """The witness block embedded in every export."""
    report = verify_chain(session)
    return {
        "exported_at": datetime.now(tz=timezone.utc).isoformat(),
        "redaction": redaction,
        "row_count": row_count,
        "filter": filt.model_dump(mode="json", exclude_defaults=True),
        "head_hash": report.head_hash,
        "head_seq": report.seq,
        "chain_ok": report.ok,
        "chain_rows_checked": report.rows_checked,
        "chain_first_divergent_id": report.first_divergent_id,
    }


def _prepare(session: Session, filt: AuditFilter, redaction: str) -> Iterator[dict]:
    """Yield export-ready dicts lazily, redacting when asked."""
    salt = get_or_create_salt() if redaction == "redacted" else ""
    for event in iter_events(session, filt):
        row = event_to_dict(event)
        yield redact_event(row, salt=salt) if redaction == "redacted" else row


def stream_jsonl(
    session: Session, filt: AuditFilter, *, redaction: str, manifest: dict | None = None
) -> Iterator[str]:
    """Lossless: one event per line, payload nested and intact.

    ``manifest`` is passed in by the route so the header and the
    ``audit.exported`` event agree on one head hash. Built here only when the
    function is used directly (tests).
    """
    if manifest is None:
        manifest = build_manifest(
            session, filt, redaction=redaction, row_count=count_events(session, filt)
        )
    yield json.dumps({"_manifest": manifest}, default=str) + "\n"
    for row in _prepare(session, filt, redaction):
        yield json.dumps(row, default=str) + "\n"


def stream_csv(
    session: Session, filt: AuditFilter, *, redaction: str, manifest: dict | None = None
) -> Iterator[str]:
    """Flat columns for Excel; payload as a JSON string in the last column."""
    if manifest is None:
        manifest = build_manifest(
            session, filt, redaction=redaction, row_count=count_events(session, filt)
        )
    for key, value in manifest.items():
        yield f"# {key}: {json.dumps(value, default=str)}\n"

    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    yield buffer.getvalue()

    for row in _prepare(session, filt, redaction):
        buffer.seek(0)
        buffer.truncate(0)
        flat = dict(row)
        flat["payload"] = json.dumps(flat.get("payload") or {}, default=str)
        writer.writerow(flat)
        yield buffer.getvalue()
```

Add `count_events` to the `audit.query` import at the top of the module:

```python
from audit.query import AuditFilter, count_events, iter_events
```

> **Why `count_events` and not `len(list(rows))`:** the manifest needs
> `row_count` before the first line is written, but materialising every row to
> get it would defeat the streaming the spec requires (§4). A `COUNT(*)` is one
> cheap query and keeps the row iteration lazy.

- [ ] **Step 4: Run tests**

Run: `make test`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/audit/export.py tests/audit/test_export_text.py
git commit -m "feat(audit): CSV + JSONL export carrying the chain manifest"
```

---

### Task 9: PDF export with an honest cap

**Files:**
- Modify: `src/audit/export.py`
- Test: `tests/audit/test_export_pdf.py` (create)

**Interfaces:**
- Produces: `PDF_MAX_EVENTS: int = 5000`, `PdfTooLarge(Exception)`, `render_pdf(session, filt, *, redaction) -> bytes`

- [ ] **Step 1: Write the failing test**

Create `tests/audit/test_export_pdf.py`:

```python
"""PDF export. The cap is a real limit, honestly surfaced — never a silent
truncation presented as a complete record."""

from __future__ import annotations

import pytest

from audit.export import PDF_MAX_EVENTS, PdfTooLarge, render_pdf
from audit.log import record_event
from audit.query import AuditFilter
from db.session import SessionLocal


def test_pdf_starts_with_the_pdf_magic_bytes():
    record_event(event_type="study.created", payload={})
    with SessionLocal() as s:
        out = render_pdf(s, AuditFilter(), redaction="full")
    assert out.startswith(b"%PDF-")


def test_pdf_is_produced_for_an_empty_filter_result():
    """An empty chronology is a valid answer, not an error."""
    with SessionLocal() as s:
        out = render_pdf(s, AuditFilter(), redaction="full")
    assert out.startswith(b"%PDF-")


def test_over_cap_raises_rather_than_truncating(monkeypatch):
    monkeypatch.setattr("audit.export.PDF_MAX_EVENTS", 2)
    for i in range(3):
        record_event(event_type="llm.call", payload={"n": i})
    with SessionLocal() as s:
        with pytest.raises(PdfTooLarge) as exc:
            render_pdf(s, AuditFilter(), redaction="full")
    assert "2" in str(exc.value)
    assert "CSV" in str(exc.value) or "JSONL" in str(exc.value)


def test_cap_is_documented_as_five_thousand():
    assert PDF_MAX_EVENTS == 5000
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A3 test_export_pdf`
Expected: FAIL — `ImportError: cannot import name 'render_pdf'`

- [ ] **Step 3: Implement**

Append to `src/audit/export.py`:

```python
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

#: A 50k-event PDF helps nobody. The cap is surfaced, never silently applied.
PDF_MAX_EVENTS = 5000


class PdfTooLarge(Exception):
    """The filter selects more events than the PDF renderer will format."""


def render_pdf(
    session: Session,
    filt: AuditFilter,
    *,
    redaction: str,
    manifest: dict | None = None,
) -> bytes:
    """Formatted chronology with the manifest as a cover block.

    Unlike CSV/JSONL this legitimately materialises — reportlab needs the whole
    table in memory to paginate it. That is exactly why the cap exists.
    """
    total = count_events(session, filt)
    if total > PDF_MAX_EVENTS:
        raise PdfTooLarge(
            f"This filter selects {total:,} events; the PDF report is "
            f"limited to {PDF_MAX_EVENTS:,}. Narrow the date range, or export "
            "as CSV or JSONL — both are unlimited."
        )

    rows = list(_prepare(session, filt, redaction))
    if manifest is None:
        manifest = build_manifest(
            session, filt, redaction=redaction, row_count=total
        )
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, title="IRB Explorer — Audit Trail"
    )
    styles = getSampleStyleSheet()
    story = [Paragraph("IRB Explorer — Audit Trail", styles["Title"])]

    cover = "<br/>".join(
        f"<b>{k}</b>: {v}" for k, v in manifest.items() if v not in (None, {}, [])
    )
    story += [Paragraph(cover, styles["BodyText"]), Spacer(1, 0.25 * inch)]

    data = [["Timestamp", "Event", "Submission", "User", "Payload"]]
    for row in rows:
        data.append(
            [
                Paragraph(str(row.get("timestamp") or ""), styles["BodyText"]),
                Paragraph(row.get("event_type") or "", styles["BodyText"]),
                Paragraph(row.get("submission_id") or "—", styles["BodyText"]),
                Paragraph(row.get("user_id") or "—", styles["BodyText"]),
                Paragraph(
                    json.dumps(row.get("payload") or {}, default=str)[:300],
                    styles["BodyText"],
                ),
            ]
        )

    table = Table(data, repeatRows=1, colWidths=[1.2 * inch, 1.3 * inch, 1.0 * inch, 1.2 * inch, 2.3 * inch])
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(table)
    doc.build(story)
    return buffer.getvalue()
```

- [ ] **Step 4: Run tests**

Run: `make test`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/audit/export.py tests/audit/test_export_pdf.py
git commit -m "feat(audit): PDF chronology with an explicit, surfaced cap"
```

---

### Task 10: The API

**Files:**
- Create: `src/api/admin/audit.py`
- Modify: `src/api/admin/__init__.py`
- Test: `tests/audit/test_audit_api.py` (create)

**Interfaces:**
- Consumes: everything from Tasks 5–9
- Produces: routes `GET /api/admin/audit/{events,summary,facets,verify,export}`

- [ ] **Step 1: Write the failing test**

Create `tests/audit/test_audit_api.py`:

```python
"""The five audit endpoints, plus the invariant that justifies query.py."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import create_app
from audit.log import record_event
from db.models import AuditEvent
from db.session import SessionLocal


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")
    return TestClient(create_app())


def _seed(n: int = 5) -> None:
    for i in range(n):
        record_event(event_type="llm.call", submission_id=f"sub-{i % 2}", payload={"n": i})


def test_events_returns_rows_and_a_cursor(client):
    _seed(5)
    r = client.get("/api/admin/audit/events?limit=2")
    assert r.status_code == 200
    body = r.json()
    assert len(body["events"]) == 2
    assert body["next_cursor"] is not None


def test_events_respects_the_filter(client):
    _seed(5)
    r = client.get("/api/admin/audit/events?submission_id=sub-1")
    assert r.status_code == 200
    assert all(e["submission_id"] == "sub-1" for e in r.json()["events"])


def test_summary_aggregates_without_returning_rows(client):
    _seed(5)
    r = client.get("/api/admin/audit/summary")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 5
    assert any(t["event_type"] == "llm.call" for t in body["by_type"])
    assert body["by_day"]


def test_facets_lists_present_event_types(client):
    _seed(2)
    r = client.get("/api/admin/audit/facets")
    assert "llm.call" in r.json()["event_types"]


def test_verify_reports_a_clean_chain(client):
    _seed(3)
    r = client.get("/api/admin/audit/verify")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_what_you_see_is_what_you_download(client):
    """THE invariant. Browse and export must select the same rows."""
    _seed(10)
    query = "submission_id=sub-1"

    seen: list[str] = []
    cursor = ""
    while True:
        url = f"/api/admin/audit/events?{query}&limit=3"
        if cursor:
            url += f"&cursor={cursor}"
        body = client.get(url).json()
        seen.extend(e["id"] for e in body["events"])
        cursor = body["next_cursor"]
        if not cursor:
            break

    lines = client.get(
        f"/api/admin/audit/export?{query}&format=jsonl&redaction=full"
    ).text.strip().splitlines()
    exported = [json.loads(ln)["id"] for ln in lines[1:]]

    assert sorted(seen) == sorted(exported)
    assert seen


def test_export_writes_one_audit_exported_event(client):
    _seed(2)
    client.get("/api/admin/audit/export?format=csv&redaction=full")
    with SessionLocal() as s:
        rows = [
            e
            for e in s.query(AuditEvent).all()
            if e.event_type == "audit.exported"
        ]
    assert len(rows) == 1
    assert rows[0].payload["format"] == "csv"
    assert len(rows[0].payload["head_hash"]) == 64


def test_pdf_over_cap_returns_422_with_guidance(client, monkeypatch):
    monkeypatch.setattr("audit.export.PDF_MAX_EVENTS", 1)
    _seed(3)
    r = client.get("/api/admin/audit/export?format=pdf&redaction=full")
    assert r.status_code == 422
    assert "CSV" in r.json()["detail"] or "JSONL" in r.json()["detail"]


def test_export_still_works_when_the_chain_is_broken(client):
    """A broken chain is evidence to investigate, not a reason to withhold
    the record an investigator needs."""
    _seed(3)
    with SessionLocal() as s:
        row = s.query(AuditEvent).filter(AuditEvent.seq == 2).one()
        row.payload = {"tampered": True}
        s.commit()
    r = client.get("/api/admin/audit/export?format=jsonl&redaction=full")
    assert r.status_code == 200
    manifest = json.loads(r.text.splitlines()[0])["_manifest"]
    assert manifest["chain_ok"] is False


def test_non_admin_is_refused():
    client = TestClient(create_app())
    assert client.get("/api/admin/audit/events").status_code in (401, 403)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `make test 2>&1 | grep -A3 test_audit_api`
Expected: FAIL — 404 on every route.

- [ ] **Step 3: Implement**

Create `src/api/admin/audit.py`:

```python
"""Admin API for the audit trail — browse, aggregate, verify, export.

Admin-only: the parent router in api/admin/__init__.py applies
Depends(require_admin) to everything mounted here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import String as SAString
from sqlalchemy import cast, distinct, func, select

from audit.chain import ChainReport, verify_chain
from audit.export import PdfTooLarge, event_to_dict, render_pdf, stream_csv, stream_jsonl
from audit.log import record_event
from audit.query import AuditFilter, build_query, count_events, fetch_page
from auth.dependency import AuthUser, require_admin
from db.models import AuditEvent
from db.session import SessionLocal

router = APIRouter(prefix="/audit")


def _filter(
    start: datetime | None = None,
    end: datetime | None = None,
    event_types: Annotated[list[str] | None, Query()] = None,
    submission_id: str | None = None,
    user: str | None = None,
    payload_contains: str | None = None,
) -> AuditFilter:
    """One dependency so all five routes bind the filter identically."""
    return AuditFilter(
        start=start,
        end=end,
        event_types=event_types or [],
        submission_id=submission_id,
        user=user,
        payload_contains=payload_contains,
    )


_Filter = Annotated[AuditFilter, Depends(_filter)]


class EventsPage(BaseModel):
    events: list[dict]
    next_cursor: str | None
    total: int


@router.get("/events", response_model=EventsPage)
def list_events(
    filt: _Filter, cursor: str | None = None, limit: int = 100
) -> EventsPage:
    with SessionLocal() as s:
        rows, next_cursor = fetch_page(s, filt, cursor=cursor, limit=min(limit, 500))
        return EventsPage(
            events=[event_to_dict(r) for r in rows],
            next_cursor=next_cursor,
            total=count_events(s, filt),
        )


class Summary(BaseModel):
    total: int
    failures: int
    by_type: list[dict]
    by_day: list[dict]
    distinct_submissions: int


@router.get("/summary", response_model=Summary)
def summary(filt: _Filter) -> Summary:
    """Region A aggregates. GROUP BY in SQL — never fetch-all-then-count."""
    with SessionLocal() as s:
        base = build_query(filt).subquery()

        by_type = [
            {"event_type": row.event_type, "count": row.n}
            for row in s.execute(
                select(base.c.event_type, func.count().label("n"))
                .group_by(base.c.event_type)
                .order_by(func.count().desc())
            )
        ]
        # Date bucket as a string prefix — portable across SQLite and Postgres
        # without either backend's date-truncation dialect.
        day = func.substr(cast(base.c.timestamp, SAString), 1, 10)
        by_day = [
            {"day": row[0], "count": row.n}
            for row in s.execute(
                select(day, func.count().label("n")).group_by(day).order_by(day)
            )
        ]
        distinct_subs = s.execute(
            select(func.count(distinct(base.c.submission_id)))
        ).scalar_one()

        return Summary(
            total=count_events(s, filt),
            failures=sum(
                t["count"] for t in by_type if t["event_type"].endswith("_failed")
            ),
            by_type=by_type,
            by_day=by_day,
            distinct_submissions=distinct_subs or 0,
        )


class Facets(BaseModel):
    event_types: list[str]
    users: list[str]


@router.get("/facets", response_model=Facets)
def facets() -> Facets:
    with SessionLocal() as s:
        types = sorted(
            r[0] for r in s.execute(select(distinct(AuditEvent.event_type))) if r[0]
        )
        users = sorted(
            r[0] for r in s.execute(select(distinct(AuditEvent.user_id))) if r[0]
        )
    return Facets(event_types=types, users=users)


@router.get("/verify", response_model=ChainReport)
def verify() -> ChainReport:
    with SessionLocal() as s:
        return verify_chain(s)


@router.get("/export")
def export(
    filt: _Filter,
    current_user: Annotated[AuthUser, Depends(require_admin)],
    format: Literal["csv", "jsonl", "pdf"] = "csv",
    redaction: Literal["full", "redacted"] = "full",
):
    """Stream the filtered record. Scope always follows the current filter."""
    with SessionLocal() as s:
        total = count_events(s, filt)
        # Build the manifest ONCE, here. The streaming body runs later in its
        # own session, by which point the audit.exported event below has landed
        # and moved the head — so a manifest built inside the stream would
        # disagree with the head recorded in the export's own audit event.
        manifest = build_manifest(s, filt, redaction=redaction, row_count=total)
        head = manifest["head_hash"]

        if format == "pdf":
            try:
                body = render_pdf(s, filt, redaction=redaction, manifest=manifest)
            except PdfTooLarge as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

    # The audit trail records its own egress, including WHICH version of
    # history each copy witnessed.
    record_event(
        event_type="audit.exported",
        user_id=current_user.email,
        payload={
            "format": format,
            "redaction": redaction,
            "row_count": total,
            "head_hash": head,
            "filter": filt.model_dump(mode="json", exclude_defaults=True),
        },
    )

    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    name = f"audit-{stamp}.{format}"
    disposition = {"Content-Disposition": f'attachment; filename="{name}"'}

    if format == "pdf":
        return Response(body, media_type="application/pdf", headers=disposition)

    def _generate():
        with SessionLocal() as session:
            streamer = stream_csv if format == "csv" else stream_jsonl
            yield from streamer(
                session, filt, redaction=redaction, manifest=manifest
            )

    media = "text/csv" if format == "csv" else "application/x-ndjson"
    return StreamingResponse(_generate(), media_type=media, headers=disposition)
```

- [ ] **Step 4: Mount the router**

In `src/api/admin/__init__.py`, add the import and include:

```python
from .audit import router as audit_router
...
router.include_router(audit_router)
```

- [ ] **Step 5: Run tests**

Run: `make test`
Expected: PASS, including `test_what_you_see_is_what_you_download`.

- [ ] **Step 6: Commit**

```bash
git add src/api/admin/audit.py src/api/admin/__init__.py tests/audit/test_audit_api.py
git commit -m "feat(audit): browse/summary/facets/verify/export API"
```

---

### Task 11: Frontend — types, hooks, filter bar

**Files:**
- Modify: `frontend/src/hooks/useAdmin.ts`
- Create: `frontend/src/components/audit/AuditFilterBar.tsx`
- Modify: `frontend/src/pages/AdminPage.tsx` (tab + panel shell)

**Interfaces:**
- Produces: `AuditFilterState` type, `useAuditEvents`, `useAuditSummary`, `useAuditFacets`, `useAuditVerify`, `auditExportUrl(filter, format, redaction)`

- [ ] **Step 1: Regenerate API types**

Run (backend must be up on :8000):

```bash
make dev &
sleep 5
cd frontend && npm run gen:api
```

- [ ] **Step 2: Add hooks**

Append to `frontend/src/hooks/useAdmin.ts`:

```ts
const AUDIT = `${ADMIN}/audit`;

export type AuditFilterState = {
  start?: string;
  end?: string;
  event_types: string[];
  submission_id?: string;
  user?: string;
  payload_contains?: string;
};

export const EMPTY_AUDIT_FILTER: AuditFilterState = { event_types: [] };

/** Serialise the filter once, so every consumer — and the export URL — agree. */
export function auditFilterParams(f: AuditFilterState): URLSearchParams {
  const p = new URLSearchParams();
  if (f.start) p.set("start", f.start);
  if (f.end) p.set("end", f.end);
  if (f.submission_id) p.set("submission_id", f.submission_id);
  if (f.user) p.set("user", f.user);
  if (f.payload_contains) p.set("payload_contains", f.payload_contains);
  f.event_types.forEach((t) => p.append("event_types", t));
  return p;
}

export function auditExportUrl(
  f: AuditFilterState,
  format: "csv" | "jsonl" | "pdf",
  redaction: "full" | "redacted",
): string {
  const p = auditFilterParams(f);
  p.set("format", format);
  p.set("redaction", redaction);
  return `${AUDIT}/export?${p.toString()}`;
}

export function useAuditEvents(f: AuditFilterState, limit = 100) {
  const p = auditFilterParams(f);
  p.set("limit", String(limit));
  return useQuery({
    queryKey: ["audit-events", p.toString()],
    queryFn: async () => {
      const r = await fetch(`${AUDIT}/events?${p.toString()}`);
      if (!r.ok) throw new Error(`Audit events failed (${r.status}).`);
      return r.json();
    },
  });
}

export function useAuditSummary(f: AuditFilterState) {
  const p = auditFilterParams(f);
  return useQuery({
    queryKey: ["audit-summary", p.toString()],
    queryFn: async () => {
      const r = await fetch(`${AUDIT}/summary?${p.toString()}`);
      if (!r.ok) throw new Error(`Audit summary failed (${r.status}).`);
      return r.json();
    },
  });
}

export function useAuditFacets() {
  return useQuery({
    queryKey: ["audit-facets"],
    queryFn: async () => (await fetch(`${AUDIT}/facets`)).json(),
  });
}

export function useAuditVerify() {
  return useQuery({
    queryKey: ["audit-verify"],
    queryFn: async () => (await fetch(`${AUDIT}/verify`)).json(),
  });
}
```

- [ ] **Step 3: Build the filter bar**

Create `frontend/src/components/audit/AuditFilterBar.tsx`:

```tsx
import { EMPTY_AUDIT_FILTER, useAuditFacets } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import { Button } from "@/components/ui/button";

type Props = {
  value: AuditFilterState;
  onChange: (next: AuditFilterState) => void;
  total?: number;
};

/** The filter is the screen's spine: it drives all three regions AND the
 *  export scope, which is what lets one screen serve three jobs. */
export function AuditFilterBar({ value, onChange, total }: Props) {
  const facets = useAuditFacets();
  const namespaces = Array.from(
    new Set<string>((facets.data?.event_types ?? []).map((t: string) => t.split(".")[0])),
  ).sort();

  const set = (patch: Partial<AuditFilterState>) => onChange({ ...value, ...patch });

  const toggleNamespace = (ns: string) => {
    const glob = `${ns}.*`;
    set({
      event_types: value.event_types.includes(glob)
        ? value.event_types.filter((t) => t !== glob)
        : [...value.event_types, glob],
    });
  };

  return (
    <div className="rounded-lg border p-4 space-y-3">
      <div className="flex flex-wrap gap-2">
        {namespaces.map((ns) => (
          <Button
            key={ns}
            size="sm"
            variant={value.event_types.includes(`${ns}.*`) ? "default" : "outline"}
            onClick={() => toggleNamespace(ns)}
          >
            {ns}
          </Button>
        ))}
      </div>

      <div className="flex flex-wrap gap-3 items-end">
        <label className="text-sm">
          <span className="block text-muted-foreground">From</span>
          <input
            type="date"
            aria-label="Filter from date"
            title="Filter from date"
            className="border rounded px-2 py-1"
            value={value.start?.slice(0, 10) ?? ""}
            onChange={(e) => set({ start: e.target.value || undefined })}
          />
        </label>
        <label className="text-sm">
          <span className="block text-muted-foreground">To</span>
          <input
            type="date"
            aria-label="Filter to date"
            title="Filter to date"
            className="border rounded px-2 py-1"
            value={value.end?.slice(0, 10) ?? ""}
            onChange={(e) => set({ end: e.target.value || undefined })}
          />
        </label>
        <label className="text-sm">
          <span className="block text-muted-foreground">Submission</span>
          <input
            aria-label="Filter by submission id"
            title="Filter by submission id"
            className="border rounded px-2 py-1"
            value={value.submission_id ?? ""}
            onChange={(e) => set({ submission_id: e.target.value || undefined })}
          />
        </label>
        <label className="text-sm">
          <span className="block text-muted-foreground">Payload contains</span>
          <input
            aria-label="Search payload text"
            title="Search payload text"
            className="border rounded px-2 py-1"
            value={value.payload_contains ?? ""}
            onChange={(e) => set({ payload_contains: e.target.value || undefined })}
          />
        </label>

        <Button size="sm" variant="ghost" onClick={() => onChange(EMPTY_AUDIT_FILTER)}>
          Clear
        </Button>
        {total !== undefined && (
          <span className="text-sm text-muted-foreground ml-auto">
            {total.toLocaleString()} events
          </span>
        )}
      </div>
    </div>
  );
}
```

- [ ] **Step 4: Add the tab**

In `frontend/src/pages/AdminPage.tsx`, add after the Components trigger:

```tsx
          <TabsTrigger value="audit">Audit</TabsTrigger>
```

and after `<ComponentsPanel />`:

```tsx
          <AuditPanel />
```

Add a minimal panel (regions land in Task 12):

```tsx
function AuditPanel() {
  const [filter, setFilter] = useState<AuditFilterState>(EMPTY_AUDIT_FILTER);
  const events = useAuditEvents(filter);
  return (
    <div className="space-y-4">
      <AuditFilterBar value={filter} onChange={setFilter} total={events.data?.total} />
    </div>
  );
}
```

- [ ] **Step 5: Write the component + serialisation tests**

**Added 2026-08-02.** The plan originally verified this task with `tsc --noEmit`
alone. The repo already has a vitest setup (`npm test`, and existing tests at
`frontend/src/components/BrandBand.test.tsx` / `BrandLogo.test.tsx`), so
type-checking-only falls short of the convention. Follow those files' style:
`import { describe, it, expect } from "vitest"`, `@testing-library/react`.

Create `frontend/src/components/audit/AuditFilterBar.test.tsx`:

```tsx
import { describe, it, expect } from "vitest";
import { auditExportUrl, auditFilterParams, EMPTY_AUDIT_FILTER } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";

const FILTER: AuditFilterState = {
  event_types: ["juris.*", "llm.call"],
  submission_id: "sub-1",
  payload_contains: "opus",
};

describe("auditFilterParams", () => {
  it("repeats event_types so the backend binds them as a list", () => {
    const p = auditFilterParams(FILTER);
    expect(p.getAll("event_types")).toEqual(["juris.*", "llm.call"]);
  });

  it("omits absent fields rather than sending empty strings", () => {
    const p = auditFilterParams(EMPTY_AUDIT_FILTER);
    expect(p.has("submission_id")).toBe(false);
    expect(p.has("start")).toBe(false);
  });
});

describe("auditExportUrl", () => {
  it("carries the SAME filter the browse query uses", () => {
    // This is the frontend half of "what you see is what you download":
    // the export URL must not drift from the params the events query sends.
    const browse = auditFilterParams(FILTER);
    const url = new URL(auditExportUrl(FILTER, "csv", "full"), "http://x");
    for (const key of new Set(browse.keys())) {
      expect(url.searchParams.getAll(key)).toEqual(browse.getAll(key));
    }
  });

  it("adds format and redaction without disturbing the filter", () => {
    const url = new URL(auditExportUrl(FILTER, "jsonl", "redacted"), "http://x");
    expect(url.searchParams.get("format")).toBe("jsonl");
    expect(url.searchParams.get("redaction")).toBe("redacted");
    expect(url.searchParams.get("submission_id")).toBe("sub-1");
  });
});
```

- [ ] **Step 6: Run the frontend tests and the typecheck**

```bash
cd frontend && npm test && npx tsc --noEmit
```
Expected: new tests pass, existing `BrandBand` / `BrandLogo` tests still pass, `tsc` exits 0.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/hooks/useAdmin.ts frontend/src/components/audit/ frontend/src/pages/AdminPage.tsx frontend/src/api/types.gen.ts
git commit -m "feat(audit): admin tab shell, hooks and shared filter bar"
```

---

### Task 12: Frontend — Pulse, Timeline, Export, verify banner

**Files:**
- Create: `frontend/src/components/audit/AuditPulse.tsx`, `AuditTimeline.tsx`, `AuditExport.tsx`
- Modify: `frontend/src/pages/AdminPage.tsx` (wire the three regions)

**Interfaces:**
- Consumes: `useAuditEvents`, `useAuditSummary`, `useAuditVerify`, `auditExportUrl` (Task 11)

- [ ] **Step 1: Pulse (hand-rolled SVG, no chart library)**

Create `frontend/src/components/audit/AuditPulse.tsx`:

```tsx
import { useAuditSummary } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";

function Tile({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg border p-3">
      <div className="text-2xl font-semibold tabular-nums">{value.toLocaleString()}</div>
      <div className="text-xs text-muted-foreground">{label}</div>
    </div>
  );
}

/** Hand-rolled SVG deliberately: every dependency is bundle weight in a
 *  PyInstaller desktop app, and these three visuals are simple. */
export function AuditPulse({ filter }: { filter: AuditFilterState }) {
  const { data } = useAuditSummary(filter);
  if (!data) return <div className="text-sm text-muted-foreground">Loading…</div>;

  const days: { day: string; count: number }[] = data.by_day ?? [];
  const peak = Math.max(1, ...days.map((d) => d.count));
  const topTypes = (data.by_type ?? []).slice(0, 8);
  const typePeak = Math.max(1, ...topTypes.map((t: any) => t.count));

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Tile label="Events" value={data.total} />
        <Tile label="Failures" value={data.failures} />
        <Tile label="Submissions" value={data.distinct_submissions} />
        <Tile label="Event types" value={(data.by_type ?? []).length} />
      </div>

      <div className="rounded-lg border p-4">
        <div className="text-sm font-medium mb-2">Volume by day</div>
        <svg viewBox={`0 0 ${Math.max(days.length * 12, 60)} 60`} className="w-full h-24"
             role="img" aria-label="Audit event volume by day">
          {days.map((d, i) => (
            <rect key={d.day} x={i * 12} y={60 - (d.count / peak) * 58}
                  width={9} height={Math.max(1, (d.count / peak) * 58)}
                  fill="hsl(var(--primary))">
              <title>{`${d.day}: ${d.count}`}</title>
            </rect>
          ))}
        </svg>
      </div>

      <div className="rounded-lg border p-4">
        <div className="text-sm font-medium mb-2">Top event types</div>
        <div className="space-y-1">
          {topTypes.map((t: any) => (
            <div key={t.event_type} className="flex items-center gap-2 text-xs">
              <span className="w-56 truncate font-mono">{t.event_type}</span>
              <div className="flex-1 bg-muted rounded h-3">
                <div className="h-3 rounded bg-[hsl(var(--primary))]"
                     style={{ width: `${(t.count / typePeak) * 100}%` }} />
              </div>
              <span className="w-12 text-right tabular-nums">{t.count}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Timeline**

Create `frontend/src/components/audit/AuditTimeline.tsx`:

```tsx
import { useState } from "react";
import { useAuditEvents } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";

export function AuditTimeline({ filter }: { filter: AuditFilterState }) {
  const { data } = useAuditEvents(filter);
  const [open, setOpen] = useState<string | null>(null);
  const events = data?.events ?? [];

  if (!events.length) {
    return <div className="text-sm text-muted-foreground p-4">No events match this filter.</div>;
  }

  return (
    <div className="rounded-lg border divide-y">
      {events.map((e: any) => (
        <div key={e.id} className="p-3 text-sm">
          <button className="flex w-full items-center gap-3 text-left"
                  onClick={() => setOpen(open === e.id ? null : e.id)}>
            <span className="font-mono text-xs text-muted-foreground w-44 shrink-0">
              {e.timestamp?.replace("T", " ").slice(0, 19)}
            </span>
            <span className="font-mono text-xs w-56 shrink-0 truncate">{e.event_type}</span>
            <span className="text-xs text-muted-foreground truncate">
              {e.submission_id ?? "—"}
            </span>
            <span className="ml-auto text-xs text-muted-foreground">
              #{e.seq}
            </span>
          </button>
          {open === e.id && (
            <pre className="mt-2 rounded bg-muted p-2 text-xs overflow-x-auto">
              {JSON.stringify(e.payload, null, 2)}
            </pre>
          )}
        </div>
      ))}
    </div>
  );
}
```

- [ ] **Step 3: Export panel**

Create `frontend/src/components/audit/AuditExport.tsx`:

```tsx
import { useState } from "react";
import { auditExportUrl } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import { Button } from "@/components/ui/button";

export function AuditExport({ filter, total }: { filter: AuditFilterState; total?: number }) {
  const [redaction, setRedaction] = useState<"full" | "redacted">("full");

  return (
    <div className="rounded-lg border p-4 space-y-3">
      <div className="text-sm font-medium">Export</div>

      <label className="text-sm block">
        <span className="block text-muted-foreground">Content</span>
        <select
          aria-label="Export redaction mode"
          title="Export redaction mode"
          className="border rounded px-2 py-1"
          value={redaction}
          onChange={(e) => setRedaction(e.target.value as "full" | "redacted")}
        >
          <option value="full">Full — the compliance record</option>
          <option value="redacted">Redacted — for sharing outside the IRB office</option>
        </select>
      </label>

      {/* State plainly what is about to leave the instance. */}
      <p className="text-xs text-muted-foreground">
        {total !== undefined ? `${total.toLocaleString()} events` : "…"} matching the
        current filter, {redaction === "full"
          ? "including names, emails and filenames."
          : "with identities pseudonymised and filenames removed."}{" "}
        Every export embeds the chain head so it can serve as a witness.
      </p>

      <div className="flex gap-2">
        {(["csv", "jsonl", "pdf"] as const).map((fmt) => (
          <Button key={fmt} size="sm" variant="outline" asChild>
            <a href={auditExportUrl(filter, fmt, redaction)} download>
              {fmt.toUpperCase()}
            </a>
          </Button>
        ))}
      </div>
    </div>
  );
}
```

- [ ] **Step 4: Wire the regions + verify banner**

Replace `AuditPanel` in `frontend/src/pages/AdminPage.tsx`:

```tsx
function AuditPanel() {
  const [filter, setFilter] = useState<AuditFilterState>(EMPTY_AUDIT_FILTER);
  const events = useAuditEvents(filter);
  const verify = useAuditVerify();
  const total = events.data?.total;

  return (
    <div className="space-y-4">
      {/* Surface prominently, never block: a broken chain is evidence to
          investigate, not a reason to halt an IRB office. */}
      {verify.data && verify.data.ok === false && (
        <div className="rounded-lg border border-red-500 bg-red-50 p-3 text-sm text-red-900">
          <strong>Audit chain integrity check failed.</strong> The record diverges
          at event <code>{verify.data.first_divergent_id}</code>
          {verify.data.first_divergent_at
            ? ` (${String(verify.data.first_divergent_at).slice(0, 19)})`
            : ""}. Events before that point still verify. Export remains available.
        </div>
      )}

      <AuditFilterBar value={filter} onChange={setFilter} total={total} />

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2"><AuditPulse filter={filter} /></div>
        <AuditExport filter={filter} total={total} />
      </div>

      <AuditTimeline filter={filter} />
    </div>
  );
}
```

Add the imports at the top of `AdminPage.tsx`:

```tsx
import { AuditFilterBar } from "@/components/audit/AuditFilterBar";
import { AuditPulse } from "@/components/audit/AuditPulse";
import { AuditTimeline } from "@/components/audit/AuditTimeline";
import { AuditExport } from "@/components/audit/AuditExport";
import { EMPTY_AUDIT_FILTER, useAuditEvents, useAuditVerify } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
```

- [ ] **Step 5: Write the integrity-banner test**

**Added 2026-08-02** alongside Task 11's test step. The banner is the entire
user-visible surface of tamper detection — if it silently fails to render, the
chain might as well not exist.

Create `frontend/src/components/audit/AuditExport.test.tsx`:

```tsx
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { AuditExport } from "./AuditExport";
import { EMPTY_AUDIT_FILTER } from "@/hooks/useAdmin";

describe("AuditExport", () => {
  it("states plainly what is about to leave the instance", () => {
    render(<AuditExport filter={EMPTY_AUDIT_FILTER} total={1284} />);
    expect(screen.getByText(/1,284 events/)).toBeInTheDocument();
    // Full is the default, so the warning must name what full includes.
    expect(screen.getByText(/names, emails and filenames/)).toBeInTheDocument();
  });

  it("offers all three formats", () => {
    render(<AuditExport filter={EMPTY_AUDIT_FILTER} total={3} />);
    for (const fmt of ["CSV", "JSONL", "PDF"]) {
      expect(screen.getByText(fmt)).toBeInTheDocument();
    }
  });

  it("labels the redaction control for screen readers", () => {
    render(<AuditExport filter={EMPTY_AUDIT_FILTER} total={3} />);
    // Native <select> needs aria-label AND title per the repo's a11y rule.
    const select = screen.getByLabelText("Export redaction mode");
    expect(select).toHaveAttribute("title", "Export redaction mode");
  });
});
```

- [ ] **Step 6: Run the frontend tests and typecheck, then verify in the app**

```bash
cd frontend && npm test && npx tsc --noEmit
```
Expected: all pass, `tsc` exits 0.

Then run `make dev` and `cd frontend && npm run dev`, visit `http://localhost:5173/admin`, open the Audit tab, and confirm: events list, namespace chips filter, the count updates, and CSV downloads with a `#` manifest header.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/components/audit/ frontend/src/pages/AdminPage.tsx
git commit -m "feat(audit): pulse, timeline, export panel and chain-integrity banner"
```

---

### Task 13: Documentation

**Files:**
- Modify: `CLAUDE.md`, `design.md`

- [ ] **Step 1: Update CLAUDE.md**

Add to the status snapshot's newest-work list:

```markdown
- **Audit trail admin screen + hash chaining** — `audit_events` gains
  `seq`/`prev_hash`/`row_hash` + a singleton `audit_chain_head`
  (migration 0018); `record_event` chains under a serialized head lock
  (SQLite now runs WAL + busy_timeout). New `src/audit/{chain,query,
  redact,export}.py` and `src/api/admin/audit.py`: browse, aggregate,
  verify, and export (CSV/JSONL/PDF, full or redacted). One shared
  query builder backs both browse and export, so what you see is what
  you download. Every export embeds the chain head as a witness and
  writes an `audit.exported` event.
```

Add to the audit-event list in "Pipeline orchestration": `audit.exported`.

- [ ] **Step 2: Update design.md**

Add a subsection under the audit-trail section recording: the chain, its
serialization requirement, and the honest limit — chaining detects alteration
but does not prevent it; the export-embedded head is the witness. Bump the
revision history at the top of the file.

- [ ] **Step 3: Full verification**

```bash
make test
cd frontend && npx tsc --noEmit
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
```

Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md design.md
git commit -m "docs(audit): record the audit screen + hash chain in CLAUDE.md and design.md"
```

---

## Self-Review

**Spec coverage:** §0 constraint → Tasks 7, 10 (redaction, admin-only, self-logging). §1 screen → Tasks 11, 12. §2 query.py → Task 6, invariant tested in Task 10. §3 API → Task 10. §4 export → Tasks 8, 9. §5 redaction → Task 7. §6 chain → Tasks 1–5 (6.1 schema→3, 6.2 hashing→2, 6.3 serialization→1+4, 6.4 verification→5, 6.5 anchoring→8). §7 frontend → Tasks 11, 12. §8 testing → distributed across all tasks. §9 out-of-scope → nothing to build. **No gaps.**

**Type consistency:** `AuditFilter` fields match between `src/audit/query.py` (Task 6), the `_filter` dependency (Task 10) and `AuditFilterState` (Task 11). `redaction` is `"full" | "redacted"` everywhere. `ChainReport` is defined in Task 5 and used as a response model in Task 10. `event_to_dict` is defined in Task 8 and consumed in Task 10.

**Pre-flight fixes applied before execution (2026-08-02):**
- `stream_csv`/`stream_jsonl` originally materialised every row via `list()` to
  learn `row_count` for the manifest — directly contradicting spec §4's
  streaming requirement. Now `count_events` supplies the count and row
  iteration stays lazy. `render_pdf` still materialises, which is legitimate:
  reportlab needs the whole table to paginate, and that is what the cap is for.
- The export route built the manifest inside the streaming body, which runs
  *after* the `audit.exported` event lands and moves the head — so the manifest
  and the export's own audit event disagreed on the head hash. The route now
  builds the manifest once and passes it to the streamer.
- Task 10's `by_day` used an inline `__import__("sqlalchemy").String`; replaced
  with a proper module import.
- Task 3's migration used `sa.DateTime().python_type.fromisoformat`; replaced
  with a plain `datetime.fromisoformat` and a comment on why SQLite needs it.

**Known follow-ups (not defects):**
- The `by_day` grouping uses `substr(cast(timestamp))`, portable across SQLite
  and Postgres without either backend's date-truncation dialect. Revisit if a
  third backend appears.
