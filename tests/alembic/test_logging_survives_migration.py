"""Running migrations must not silence the application's loggers.

`logging.config.fileConfig` defaults `disable_existing_loggers` to True, which
sets ``disabled = True`` on every logger that already exists -- for the life of
the process, not for the duration of the migration.

That is worst exactly where it matters most. `desktop/main.py` runs
`command.upgrade(cfg, "head")` in-process at every launch, after the app's
modules are imported, so the shipped desktop build lost log-based diagnostics
from startup onward -- on a local single-user install with nobody watching a
log aggregator.

Found 2026-09-12 while making an unusable knowledge base announce itself: the
new warning could not be observed even in a test, because the autouse fixture
that applies migrations had already disabled the logger that emits it. A
diagnostic nobody can receive is not a diagnostic.
"""

from __future__ import annotations

import logging


def test_a_module_logger_still_works_after_migrations_have_run() -> None:
    """The `isolated_database` fixture has already applied every migration by
    the time this runs, which is what makes it a real regression test."""
    log = logging.getLogger("kb.retrieve")
    assert not log.disabled, (
        "migrations disabled an application logger; check "
        "`disable_existing_loggers` in alembic/env.py"
    )
    assert log.isEnabledFor(logging.WARNING)


def test_no_application_logger_was_disabled_wholesale() -> None:
    """Not just the one this was found through. `fileConfig` disables every
    logger that exists at the moment it runs, so the blast radius is whatever
    happened to be imported -- which is most of the application."""
    disabled = sorted(
        name
        for name, logger in logging.root.manager.loggerDict.items()
        if isinstance(logger, logging.Logger)
        and logger.disabled
        and not name.startswith(("alembic", "sqlalchemy"))
    )
    assert not disabled, f"migrations left these loggers disabled: {disabled}"
