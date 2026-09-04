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


# ---------------------------------------------------------------------------
# Migration 0031 — the attribution snapshot must not touch a hashed row
# ---------------------------------------------------------------------------


def _seed_chained_events(db: Path, user_id: str, rows: list[tuple[str, str, str]]) -> None:
    """Insert `rows` as a correctly-chained `audit_events` table.

    `rows` is `(id, timestamp, event_type)`; every row names `user_id` in BOTH
    actor columns, which is what makes the backfill defect reachable — a row
    with a null `user_id_fk` would be skipped by the UPDATE's WHERE clause and
    prove nothing.

    Hashes come from the PRODUCT hasher on purpose (unlike migration 0018's
    frozen copy, which is pinned for reproducibility). The property under test
    is that `verify_chain` still agrees with these rows after the migration,
    so they must be written the way `record_event` would write them today.
    """
    prev = GENESIS_HASH
    seeded = []
    for seq, (event_id, stamp, event_type) in enumerate(rows, start=1):
        row_hash = compute_row_hash(
            prev_hash=prev,
            event_id=event_id,
            timestamp=datetime.fromisoformat(stamp),
            user_id=user_id,
            user_id_fk=user_id,
            submission_id=None,
            event_type=event_type,
            payload={},
            user_name=None,  # the column does not exist yet at 0030
        )
        seeded.append((event_id, stamp, user_id, user_id, event_type, "{}",
                       "install", seq, prev, row_hash))
        prev = row_hash

    con = sqlite3.connect(db)
    con.executemany(
        "INSERT INTO audit_events (id, timestamp, user_id, user_id_fk, "
        "event_type, payload, scope, seq, prev_hash, row_hash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        seeded,
    )
    con.execute(
        "UPDATE audit_chain_head SET head_hash = ?, seq = ? WHERE id = 1",
        (prev, len(rows)),
    )
    con.commit()
    con.close()


def _alembic(root: Path, env: dict, target: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", target],
        cwd=root, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


def test_0031_does_not_break_the_chain_on_a_populated_table(tmp_path):
    """Migration 0031 must leave an existing, correctly-chained trail verifying.

    `compute_row_hash` appends `user_name` to the hashed material whenever it
    is truthy. A backfill that SET `user_name` on rows whose `row_hash` was
    computed without it would therefore change their material after the fact,
    and `verify_chain` would report `ok=False` at the first pre-0031 row —
    indistinguishable from tampering, on every install that had ever recorded
    an event. `_BACKFILL_EXCLUDED` in the migration is what prevents it.

    The suite otherwise migrates an EMPTY database, so no other test has a
    chained row for the migration to break. That is why this one stands up a
    real one.

    Mutation: delete the `if table in _BACKFILL_EXCLUDED: continue` guard in
    `alembic/versions/0031_attribution_snapshots.py::upgrade`. This fails with
    `ok=False, first_divergent_id='e-1'`; nothing else in the suite notices.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as SASession

    from audit.chain import verify_chain

    db = tmp_path / "chained.db"
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db}", "PYTHONPATH": "src"}

    _alembic(root, env, "0030_audit_event_scope")

    user_id = "11111111-2222-3333-4444-555555555555"
    con = sqlite3.connect(db)
    con.execute(
        "INSERT INTO users (id, subject_id, email, display_name, institution) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, "idp:dana", "dana@example.edu", "Dana Reyes", "Test University"),
    )
    con.commit()
    con.close()

    _seed_chained_events(
        db,
        user_id,
        [
            ("e-1", "2026-08-01 09:00:00.000000", "auth.system_admin_granted"),
            ("e-2", "2026-08-01 09:00:01.000000", "settings.changed"),
            ("e-3", "2026-08-01 09:00:02.000000", "study.created"),
        ],
    )

    _alembic(root, env, "0031_attribution_snapshots")

    engine = create_engine(f"sqlite:///{db}")
    try:
        with SASession(engine) as s:
            report = verify_chain(s)
    finally:
        engine.dispose()

    assert report.ok is True, (
        f"migration 0031 broke the chain at {report.first_divergent_id!r}; "
        "the attribution backfill must not touch already-hashed audit rows"
    )
    assert report.rows_checked == 3


def test_0031_leaves_audit_user_name_null_and_backfills_everything_else(tmp_path):
    """The trade the exclusion makes, asserted in both directions.

    Pre-0031 audit rows keep a null `user_name` (readers fall back to the live
    `users` row via `attribution.attributed_name`), while a NON-hashed actor
    column on the same database is backfilled normally. Without the second
    half, a migration whose backfill loop was broken outright would pass the
    chain test above for the wrong reason.

    Mutation: add any hashed table to `_BACKFILL_EXCLUDED`, or widen the guard
    to skip every table. The second assertion fails.
    """
    db = tmp_path / "trade.db"
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db}", "PYTHONPATH": "src"}

    _alembic(root, env, "0030_audit_event_scope")

    user_id = "99999999-8888-7777-6666-555555555555"
    con = sqlite3.connect(db)
    con.execute(
        "INSERT INTO users (id, subject_id, email, display_name, institution) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, "idp:sam", "sam@example.edu", "Sam Okonkwo", "Test University"),
    )
    con.execute(
        "INSERT INTO user_module_roles (id, user_id, module, role, granted_by, "
        "granted_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("role-1", user_id, "irb_review", "admin", user_id,
         "2026-08-02 08:00:00.000000"),
    )
    con.commit()
    con.close()

    _seed_chained_events(
        db, user_id, [("e-1", "2026-08-02 09:00:00.000000", "study.created")]
    )
    _alembic(root, env, "0031_attribution_snapshots")

    con = sqlite3.connect(db)
    audit_name = con.execute(
        "SELECT user_name FROM audit_events WHERE id = 'e-1'"
    ).fetchone()[0]
    role_name = con.execute(
        "SELECT granted_by_name FROM user_module_roles WHERE id = 'role-1'"
    ).fetchone()[0]
    con.close()

    assert audit_name is None, "a hashed audit row must not be backfilled"
    assert role_name == "Sam Okonkwo", "the backfill itself must still work"
