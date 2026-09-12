from logging.config import fileConfig

from sqlalchemy import create_engine, pool

from alembic import context
from config import get_settings
from db.models import Base

config = context.config

if config.config_file_name is not None:
    # `disable_existing_loggers` defaults to True, which sets `disabled = True`
    # on every logger that already exists -- silencing them for the life of the
    # process, not just during the migration.
    #
    # That is never what anyone wants here, and it is worst exactly where it
    # matters most: `desktop/main.py` runs `command.upgrade(cfg, "head")`
    # in-process at every launch, after the app's modules are imported. So on
    # the shipped desktop build, log-based diagnostics were dead from startup
    # onward -- on a local single-user install with no ops team watching. Found
    # 2026-09-12, when a new warning for an unusable knowledge base could not be
    # observed even in a test.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def database_url() -> str:
    """The URL to migrate — resolved here, never through the ini.

    This deliberately does NOT go through `config.set_main_option`, which is
    configparser, which runs its values through `%` interpolation. Any `%` in
    the URL — a password containing one, or a percent-escaped query value such
    as `options=-csearch_path%3Dfoo` — raised

        ValueError: invalid interpolation syntax in '...' at position 18

    before a single migration ran, naming neither the URL nor the `%` nor the
    fact that the config file had nothing to do with it. Escaping to `%%` at
    this one call site would have fixed this line and left the same trap for
    the next person to write `set_main_option`; taking the URL out of the ini
    entirely means there is no interpolated value left to escape.

    `config.attributes` is a plain dict, so an embedder (the desktop app,
    `tests/conftest.py`) can override the URL there without meeting
    configparser either. Absent an override the URL comes from settings, which
    is where it came from before — `sqlalchemy.url` in `alembic.ini` has been
    dead text since this override was introduced, and stays dead.
    """
    override = config.attributes.get("database_url")
    if override:
        return str(override)
    return get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(database_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
