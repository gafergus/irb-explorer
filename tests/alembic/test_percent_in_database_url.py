"""A `%` in `DATABASE_URL` must not stop migrations.

`alembic/env.py` used to hand the URL to `config.set_main_option`, which is
configparser, which interpolates `%`. So a password containing one, or a
percent-escaped query value like `options=-csearch_path%3Dfoo`, died with

    ValueError: invalid interpolation syntax in '...' at position 18

before a single migration ran — an error naming neither the URL, nor the `%`,
nor the fact that no config file was involved. `docs/postgres.md` recorded it
as known-broken and `tests/auth/test_upgrade_from_a_populated_install.py`
worked around it by leaving its `=` unescaped.

The fix takes the URL out of the ini entirely (`env.py::database_url`), so
this exercises the real entrypoint: `alembic upgrade head` in a subprocess,
against a URL with a literal `%` in it, all the way to a schema on disk.

Mutation that breaks this: put `config.set_main_option("sqlalchemy.url", ...)`
back in `env.py` — the upgrade exits non-zero and this fails on `returncode`.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import sqlalchemy as sa
from conftest import running_on_postgres
from sqlalchemy import create_engine

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The Postgres schema this file migrates into. Not `public`: the session
#: fixture in `conftest.py` owns and truncates that one, and a second full
#: chain applied underneath it would leave the rest of the session confused
#: about which revision it is on.
PERCENT_SCHEMA = "percent_url"


def _percent_url(tmp_path: Path) -> str:
    """A working URL that contains a literal `%`, on whichever backend we are.

    - **SQLite**: a directory whose name has one. SQLAlchemy does not unquote
      the path component of a sqlite URL, so `pct%40dir` is a real directory
      name and the `%` survives to `env.py` intact.
    - **Postgres**: the real-world case, a percent-escaped query value.
      `options=-csearch_path%3D...` is how `=` is *supposed* to be written
      inside a query parameter; SQLAlchemy unquotes it back to `-csearch_path=`
      for the driver, and the migration lands in `PERCENT_SCHEMA`.
    """
    base = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not base:
        directory = tmp_path / "pct%40dir"
        directory.mkdir()
        return f"sqlite:///{directory / 'pct.db'}"
    joiner = "&" if "?" in base else "?"
    return f"{base}{joiner}options=-csearch_path%3D{PERCENT_SCHEMA}"


def _prepare_schema() -> None:
    if not running_on_postgres():
        return
    engine = create_engine(os.environ["TEST_DATABASE_URL"].strip())
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(f"DROP SCHEMA IF EXISTS {PERCENT_SCHEMA} CASCADE"))
            conn.execute(sa.text(f"CREATE SCHEMA {PERCENT_SCHEMA}"))
    finally:
        engine.dispose()


def test_a_percent_in_the_database_url_still_migrates(tmp_path: Path) -> None:
    _prepare_schema()
    url = _percent_url(tmp_path)
    assert "%" in url

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=REPO_ROOT,
        env={**os.environ, "DATABASE_URL": url, "PYTHONPATH": "src"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "interpolation" not in result.stderr

    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            head = conn.execute(
                sa.text("SELECT version_num FROM alembic_version")
            ).scalar()
            tables = set(sa.inspect(conn).get_table_names())
    finally:
        engine.dispose()
    assert head is not None
    # Two tables from opposite ends of the chain: 0001 created `submissions`,
    # 0032 created `module_entitlements`. The whole chain ran, not a prefix.
    assert {"submissions", "module_entitlements"} <= tables
