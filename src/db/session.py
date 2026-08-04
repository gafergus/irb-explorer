import logging
from collections.abc import Iterator
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session, sessionmaker

from config import get_settings

log = logging.getLogger(__name__)

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _enable_wal(engine: Engine) -> None:
    """Convert the database FILE to WAL — once per engine, not per connection.

    ``journal_mode`` is a persistent property of the database file, not
    per-connection state: once set it survives the connection, the process and
    the machine. Running it from the pool's ``connect`` listener therefore
    bought nothing on the 2nd..Nth connection and cost audit writes on them.

    SQLite returns SQLITE_BUSY *immediately* for a journal-mode change while
    another connection holds the database open, and the busy handler is NOT
    consulted for that statement. ``busy_timeout`` could not defend it at any
    ordering — the reviewer confirmed that swapping the two pragma lines still
    failed (1 run in 14), as did guarding the write behind a ``PRAGMA
    journal_mode`` read (1 in 13). With N threads opening pooled connections at
    once, one ``connect`` would raise, ``record_event`` would raise in that
    worker thread, and its audit event was **silently lost** — on an
    audit-trail product, the worst available failure mode. See
    tests/audit/test_chain_writes.py::test_concurrent_writers_do_not_fork_the_chain
    (``assert 19 == 20``, ~1 run in 40) and tests/db/test_sqlite_pragmas.py.

    Doing it here means exactly one connection exists when the conversion runs,
    so there is nothing to contend with. This is called from ``_build_engine``
    and so runs once per ENGINE, not once per process: ``reset_engine()`` in
    tests builds a fresh engine against a fresh temp file, and that file needs
    its own conversion.
    """
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    except DatabaseError as exc:
        # Tolerated deliberately: engine construction must not explode.
        # A read-only file, a directory we cannot create the -wal/-shm
        # sidecars in, or a filesystem that refuses SQLite's shared memory all
        # land here, and none of them should stop the process from starting —
        # the app must still be able to READ an audit trail it cannot convert.
        #
        # WHAT IS LOST: WAL's reader/writer concurrency. The database keeps
        # whatever journal mode it had (normally the rollback journal), where
        # readers block writers, so contention gets slower. Correctness is NOT
        # affected: the chain's total order comes from the audit_chain_head
        # lock plus busy_timeout, and busy_timeout is set per connection in the
        # listener below, independently of this. If the file is genuinely
        # unwritable the first real audit write fails with an error naming that
        # problem, which is a far better diagnostic than a pragma blowing up at
        # engine-construction time.
        log.warning("could not enable SQLite WAL mode (%s); continuing", exc)


def _build_engine() -> Engine:
    settings = get_settings()
    connect_args: dict[str, Any] = {}
    is_sqlite = settings.database_url.startswith("sqlite")
    if is_sqlite:
        connect_args["check_same_thread"] = False
    engine = create_engine(settings.database_url, connect_args=connect_args, future=True)

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
            # busy_timeout IS genuinely per-connection state (it resets with
            # the connection), so it belongs here: it makes a contending
            # writer WAIT for the audit chain head lock rather than fail
            # instantly with "database is locked".
            #
            # journal_mode does NOT belong here — it is a property of the
            # file, and setting it under concurrency dropped audit writes.
            # See _enable_wal.
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA busy_timeout=10000")
            # SQLite defaults foreign-key enforcement OFF, and it is
            # per-connection state, so it has to be set here. Without it the
            # desktop build — the shipping artifact — silently accepts orphan
            # rows that the Postgres deployment rejects, and every FK in
            # models.py is documentation rather than a constraint.
            #
            # Found on 2026-08-04 by running the suite against Postgres for
            # the first time: tests inserting audit_events with invented
            # submission ids passed on SQLite for months and failed instantly
            # on PG. The two backends now enforce the same integrity.
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        # After the listener is registered, so the conversion's own connection
        # gets its busy_timeout too.
        _enable_wal(engine)

    return engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


def _get_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(), autoflush=False, expire_on_commit=False, future=True
        )
    return _session_factory


def SessionLocal() -> Session:
    """Open a new SQLAlchemy session bound to the current engine."""
    return _get_factory()()


def reset_engine() -> None:
    """Drop cached engine + session factory. Call this in tests after mutating
    DATABASE_URL so the next session opens against the new database."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def get_session() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
