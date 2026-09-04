"""Run a module's own alembic chain, under its own version table.

Two chains, one database, and they never meet. A module owns its tables and
ships the version scripts that create them; core owns `alembic/versions/` and
the `alembic_version` row. The separation is a `version_table` per module —
`alembic_version_consent`, `alembic_version_irb_review` — and deliberately NOT
an alembic branch, because branches share one version table and need merge
revisions, which is precisely the entanglement a separately-sellable module
must not create.

Verified against a real core-chain database (2026-09-03, re-verified
2026-09-04 after migrations 0029-0032): the module chain applies under its own
table, core's `alembic_version` is unchanged, `alembic upgrade head` on core
afterwards is a no-op, and a module table may name a core row.

There is no `downgrade_module`. Module tables are never dropped on disable or
uninstall (see the plan's global constraints), so a product operation that
removed them would contradict the thing the pack system promises — a module
switched back on must find its data where it left it. `downgrade()` in each
version script still exists, for a maintainer with a shell.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic.config import Config

from alembic import command
from auth.roles import Module
from db.session import get_engine
from modules import ModuleDescriptor
from resources import resource_root

#: `src/modules/_alembic/`, the one env.py every module runs under.
#:
#: Resolved through `resource_root()` rather than from `__file__`, because
#: alembic reads `env.py` off the filesystem and in the frozen app this
#: package lives inside the PYZ archive, where `__file__` names no real
#: directory. `IRB Explorer.spec` therefore lists `src/modules/_alembic` in
#: `datas`, and `tests/modules/test_module_migrations.py` holds it there —
#: without the entry, module migrations work in dev and fail only in the
#: signed, notarized .app, which is the most expensive place to find out.
_SHARED_ENV = resource_root() / "src" / "modules" / "_alembic"


def version_table_for(module: Module) -> str:
    """The table this module's chain records its head in.

    Derived from the enum value, so it is not a string anybody types twice and
    a module cannot be configured onto core's table by a typo.
    """
    return f"alembic_version_{module.value}"


def _ini_safe(value: str) -> str:
    """Escape a path for `Config.set_main_option`, which interpolates `%`."""
    return value.replace("%", "%%")


def _config_for(descriptor: ModuleDescriptor) -> Config:
    """An alembic config pointing at core's shared env and the pack's scripts.

    `path_separator = newline` is not cosmetic. Without it alembic falls back
    to legacy parsing that splits `version_locations` on spaces and commas,
    and a desktop pack installs under
    `~/Library/Application Support/IRB Explorer/modules/...` — three
    directories that do not exist, and a deprecation warning instead of an
    error. A newline cannot occur in a path alembic could otherwise resolve.
    """
    assert descriptor.migrations_dir is not None  # guarded by upgrade_module
    cfg = Config()
    cfg.set_main_option("script_location", _ini_safe(str(_SHARED_ENV)))
    cfg.set_main_option("version_locations", _ini_safe(str(descriptor.migrations_dir)))
    cfg.set_main_option("path_separator", "newline")
    return cfg


def upgrade_module(descriptor: ModuleDescriptor) -> None:
    """Bring ``descriptor``'s chain to its head. A no-op for a module that
    owns no tables of its own.

    The connection comes from `db.session.get_engine()` rather than a second
    engine of its own: same pool, same SQLite pragmas (WAL, `busy_timeout`,
    `foreign_keys=ON`), and no second writer contending with the app for the
    database file.

    **Transaction handling is alembic's, not ours** — deliberately, after an
    outer `engine.begin()` here was tried and produced a worse failure than
    the one it was meant to fix. On Postgres that gave the whole chain
    all-or-nothing. On SQLite it gave *half* of that: pysqlite opens an
    implicit transaction before DML but not before DDL, so a mid-chain failure
    rolled back the version stamps while leaving the created tables behind —
    schema ahead of the version table, and every retry dying on "table already
    exists". A module that can never finish installing is strictly worse than
    one that installs in two goes.

    What is guaranteed on both backends is therefore weaker and true: **the
    revision that failed is never recorded, and what IS recorded matches what
    is on disk**, so a fixed pack re-runs and resumes. This is exactly how the
    core chain has always behaved on SQLite; a module gets no worse and no
    better. `activation.py` flips entitlement only after this returns, so a
    partly-applied chain leaves the module switched off.

    No `commit()` here: `_alembic/env.py`'s `context.begin_transaction()` owns
    the transaction on the connection it is handed, and it commits. A second
    commit passed every test, which is exactly why it is not here — code that
    looks load-bearing and is not costs the next reader more than it saves.
    """
    if descriptor.migrations_dir is None:
        return
    cfg = _config_for(descriptor)
    with get_engine().connect() as connection:
        cfg.attributes["connection"] = connection
        cfg.attributes["version_table"] = version_table_for(descriptor.id)
        command.upgrade(cfg, "head")


def module_version(module: Module) -> str | None:
    """The recorded head of this module's chain, or None if it never ran.

    None means this module has never put anything in the database: it owns no
    tables, or its chain has never been applied. It does NOT mean "up to
    date" — a chain that failed part-way reports the last revision that
    actually applied, which is the point of recording it.
    """
    engine = get_engine()
    table = version_table_for(module)
    if not sa.inspect(engine).has_table(table):
        return None
    with engine.connect() as conn:
        return conn.execute(
            sa.select(sa.column("version_num")).select_from(sa.table(table))
        ).scalar()
