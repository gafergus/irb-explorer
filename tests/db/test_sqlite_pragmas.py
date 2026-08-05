"""SQLite must run in WAL with a busy timeout.

The audit hash chain serializes every writer on the audit_chain_head row.
Without WAL, readers block writers; without busy_timeout, a contending writer
raises "database is locked" immediately instead of waiting its turn.

The two pragmas are set in DIFFERENT places and must stay that way — see
test_journal_mode_is_written_once_at_engine_build.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import Engine, create_engine, event, text

from conftest import running_on_postgres
from db.session import _enable_wal, get_engine, reset_engine

#: These assert SQLite-specific engine configuration. On a Postgres run they
#: are not "failing" — they are inapplicable, and the behaviour they protect
#: (serialized audit-chain writers) is covered on Postgres by
#: tests/audit/test_chain_writes.py::test_concurrent_writers_do_not_fork_the_chain,
#: which exercises the SELECT ... FOR UPDATE branch instead.
pytestmark = pytest.mark.skipif(
    running_on_postgres(), reason="SQLite-specific engine pragmas"
)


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


def _trace_every_connection(traces: list[str]):
    """Install a sqlite3 trace callback on every new DBAPI connection.

    Registered on the ``Engine`` CLASS *before* db.session builds its engine,
    so it runs ahead of the engine-level "connect" listener and therefore sees
    the pragmas that listener issues on a raw cursor — which
    ``before_cursor_execute`` would not. This is an observation point that
    already exists; no production code was reshaped to create it.
    """

    def _install(dbapi_connection, _record) -> None:
        dbapi_connection.set_trace_callback(traces.append)

    event.listen(Engine, "connect", _install)
    return _install


def test_journal_mode_is_written_once_at_engine_build():
    """WAL is set ONCE per engine, not once per pooled connection.

    This is the regression pin for a dropped-audit-write defect. journal_mode
    is a persistent property of the database FILE, so re-issuing it on every
    connection was pure cost: SQLite returns SQLITE_BUSY *immediately* for a
    journal-mode change while another connection has the database open, and
    the busy handler is NOT consulted for that statement. So under N threads
    opening pooled connections at once, one connect() raised inside the
    listener, record_event raised in that worker thread, and its audit event
    was silently lost (~1 run in 40 of
    tests/audit/test_chain_writes.py::test_concurrent_writers_do_not_fork_the_chain,
    which fails as ``assert 19 == 20``). busy_timeout was never a defence:
    reordering the two pragmas and read-before-write guarding were both tried
    and both still failed.

    busy_timeout, by contrast, IS per-connection state and must stay in the
    listener — hence the asymmetric counts asserted below.
    """
    traces: list[str] = []
    listener = _trace_every_connection(traces)
    try:
        reset_engine()  # force a fresh engine so we observe its construction
        engine = get_engine()
        # Hold them open simultaneously: a closed connection returns to the
        # pool and gets REUSED, which would not fire "connect" again.
        conns = [engine.connect() for _ in range(4)]
        try:
            modes = [
                c.execute(text("PRAGMA journal_mode")).scalar() for c in conns
            ]
        finally:
            for c in conns:
                c.close()
    finally:
        event.remove(Engine, "connect", listener)
        reset_engine()

    journal_writes = [t for t in traces if "journal_mode=" in t.replace(" ", "")]
    busy_writes = [t for t in traces if "busy_timeout=" in t.replace(" ", "")]

    assert len(journal_writes) == 1, (
        "journal_mode must be written exactly once per engine, at build time; "
        f"saw {len(journal_writes)}: {journal_writes}"
    )
    # 4 distinct DBAPI connections were opened, and each needs its own timeout.
    assert len(busy_writes) == 4, (
        f"busy_timeout is per-connection and must be set on each; saw {busy_writes}"
    )
    # WAL is persistent, so every connection still reports it despite the
    # single write. That persistence is exactly why the per-connection write
    # was redundant.
    assert modes == ["wal"] * 4


def test_engine_construction_survives_an_unwritable_database(tmp_path):
    """A database we cannot convert must not blow up engine construction.

    The app must still be able to READ an audit trail it cannot write to. What
    is lost is WAL's reader/writer concurrency, not correctness — the chain's
    total order comes from the audit_chain_head lock plus busy_timeout. See the
    comment in db.session._enable_wal.
    """
    db_path = tmp_path / "readonly.db"
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    with engine.connect() as conn:
        conn.exec_driver_sql("CREATE TABLE t (x INTEGER)")
        conn.commit()
    engine.dispose()

    db_path.chmod(0o444)
    tmp_path.chmod(0o555)  # also block creating the -wal/-shm sidecars
    try:
        if os.access(db_path, os.W_OK):  # running as root — the chmod is moot
            pytest.skip("cannot make the file unwritable for this user")
        ro_engine = create_engine(f"sqlite:///{db_path}", future=True)
        _enable_wal(ro_engine)  # must not raise
        with ro_engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM t")).scalar() == 0
        ro_engine.dispose()
    finally:
        tmp_path.chmod(0o755)
        db_path.chmod(0o644)
