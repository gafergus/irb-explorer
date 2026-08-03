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
