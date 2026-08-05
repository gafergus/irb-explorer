"""Migration 0018 adds chain columns, the head row, and backfills history.

Backfill certifies the table as of migration day and NOTHING EARLIER — the
chain cannot speak to what happened before it existed. That honesty is exactly
why chaining was added before a pilot accumulates a year of rows.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect, text

from audit.chain import GENESIS_HASH, compute_row_hash
from db.models import AuditChainHead
from db.session import SessionLocal


def test_migrated_table_really_has_the_chain_columns():
    """Inspect the LIVE table, not the SQLAlchemy declaration.

    Reading AuditEvent.__table__ only proves models.py was edited — it passes
    even if migration 0018 never ran.

    Uses SQLAlchemy's inspector rather than PRAGMA: same intent, and it works
    on Postgres too. The PRAGMA version passed for months and then failed the
    moment the suite first ran against Postgres, which is the same class of
    blind spot this test exists to catch.
    """
    with SessionLocal() as s:
        cols = {c["name"] for c in inspect(s.get_bind()).get_columns("audit_events")}
    assert {"seq", "prev_hash", "row_hash"} <= cols


def test_head_row_exists_after_migration():
    """The migration seeds id=1 so writers never race to create it."""
    with SessionLocal() as s:
        head = s.get(AuditChainHead, 1)
    assert head is not None
    assert len(head.head_hash) == 64


def test_migrated_table_has_a_unique_seq_index():
    """`seq` must be uniquely constrained — it is the chain's total order.

    Accepts either a unique index or a unique constraint: SQLite and Postgres
    report the same declaration through different inspector surfaces.
    """
    with SessionLocal() as s:
        inspector = inspect(s.get_bind())
        unique_index_cols = [
            tuple(ix["column_names"])
            for ix in inspector.get_indexes("audit_events")
            if ix.get("unique")
        ]
        unique_constraint_cols = [
            tuple(uc["column_names"])
            for uc in inspector.get_unique_constraints("audit_events")
        ]
    assert ("seq",) in unique_index_cols + unique_constraint_cols, (
        "audit_events.seq is not uniquely constrained; the chain order is not "
        "enforced by the database"
    )


def _load_migration_0018():
    """Import the migration file directly — alembic/versions is not a package."""
    path = (
        Path(__file__).resolve().parents[2]
        / "alembic"
        / "versions"
        / "0018_audit_chain.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0018", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_0018_does_not_import_product_hashing():
    """A migration must be reproducible FOREVER.

    Importing audit.chain.compute_row_hash would mean a later change to it
    silently changes what this migration produces, so two instances migrated
    at different times would carry different genesis hashes for identical
    rows — against the spec's argument that the genesis point certifies
    migration day.
    """
    path = (
        Path(__file__).resolve().parents[2]
        / "alembic"
        / "versions"
        / "0018_audit_chain.py"
    )
    source = path.read_text()
    assert "from audit.chain import" not in source
    assert "import audit.chain" not in source


def test_frozen_migration_hash_matches_the_current_compute_row_hash():
    """Catch drift AT THE MOMENT OF THE SPLIT.

    The frozen copy is pinned on purpose and audit.chain may legitimately
    evolve past it — but if it does, the chain stops verifying the rows this
    migration backfilled. That is a real incompatibility deserving a data
    migration, and this test is what makes it visible in CI rather than
    discovered by a failed audit.
    """
    module = _load_migration_0018()
    assert module._GENESIS_HASH == GENESIS_HASH

    cases = [
        dict(
            prev_hash=GENESIS_HASH,
            event_id="evt-1",
            timestamp=datetime(2026, 1, 1, 10, 0, 0, 123456),
            user_id="a@x.org",
            user_id_fk=None,
            submission_id=None,
            event_type="study.created",
            payload={"n": 1},
        ),
        dict(
            prev_hash="f" * 64,
            event_id="evt-2",
            timestamp=datetime(2026, 6, 30, 23, 59, 59),
            user_id=None,
            user_id_fk="user-uuid",
            submission_id="sub-9",
            event_type="llm.call",
            payload={"z": [1, 2], "a": {"b": None}},
        ),
        dict(
            prev_hash="0" * 63 + "1",
            event_id="evt-3",
            timestamp=datetime(2026, 3, 2, 4, 5, 6),
            user_id=None,
            user_id_fk=None,
            submission_id=None,
            event_type="study.closed",
            payload=None,
        ),
    ]
    for case in cases:
        assert module._frozen_row_hash(**case) == compute_row_hash(**case), case


def test_backfill_chains_preexisting_rows(tmp_path):
    """Run migration 0018 against a POPULATED audit_events table.

    The autouse fixture migrates an empty file, so the backfill loop's per-row
    hashing never runs in the suite. A regression there would ship silently —
    and a wrong backfill makes every later verification report tampering that
    never happened.
    """
    db = tmp_path / "backfill.db"
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db}", "PYTHONPATH": "src"}

    def alembic(target: str) -> None:
        # Invoke through the interpreter running the suite, not a hardcoded
        # `.venv/bin/alembic`. The hardcoded path silently assumed a developer
        # checkout: CI installs into the system environment and this test was
        # the only one that cared, so it failed with FileNotFoundError while
        # every local run stayed green.
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", target],
            cwd=root, env=env, capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr

    alembic("0017_local_auth")

    seeded = [
        ("evt-1", "2026-01-01 10:00:00.000000", "a@x.org", None, None,
         "study.created", '{"n": 1}'),
        ("evt-2", "2026-01-01 10:00:01.000000", None, None, None,
         "llm.call", '{"model": "opus"}'),
        ("evt-3", "2026-01-01 10:00:02.000000", "b@x.org", None, None,
         "study.closed", "{}"),
    ]
    con = sqlite3.connect(db)
    con.executemany(
        "INSERT INTO audit_events (id, timestamp, user_id, user_id_fk, "
        "submission_id, event_type, payload) VALUES (?, ?, ?, ?, ?, ?, ?)",
        seeded,
    )
    con.commit()
    con.close()

    alembic("head")

    con = sqlite3.connect(db)
    got = con.execute(
        "SELECT id, seq, prev_hash, row_hash, timestamp, user_id, user_id_fk, "
        "submission_id, event_type, payload FROM audit_events ORDER BY seq"
    ).fetchall()
    head = con.execute(
        "SELECT head_hash, seq FROM audit_chain_head WHERE id = 1"
    ).fetchone()
    con.close()

    assert [r[1] for r in got] == [1, 2, 3]
    prev = GENESIS_HASH
    for r in got:
        assert r[2] == prev, f"prev_hash wrong at seq={r[1]}"
        expected = compute_row_hash(
            prev_hash=prev,
            event_id=r[0],
            timestamp=datetime.fromisoformat(r[4]),
            user_id=r[5],
            user_id_fk=r[6],
            submission_id=r[7],
            event_type=r[8],
            payload=json.loads(r[9]),
        )
        assert r[3] == expected, f"backfill hash mismatch at seq={r[1]}"
        prev = r[3]
    assert head == (prev, 3)
