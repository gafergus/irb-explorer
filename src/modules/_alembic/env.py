"""The one alembic env every module shares.

A module pack ships version scripts and **nothing else** — no `env.py`, no
`alembic.ini`, no `script.py.mako`. There is therefore no alembic plumbing in a
pack to get wrong, and, more to the point, no plumbing in a pack that could
reach the core chain. A pack that wanted to stamp `alembic_version` would have
to ship an env of its own, and nothing ever loads one.

`version_table` is the load-bearing option here: it is the whole mechanism
that keeps a module's chain from ever meeting the core one. Not an alembic
branch — branches share a single version table and need merge revisions, so a
customer with Consent and a customer without would be running different graphs
through the same row.

Both inputs arrive on `config.attributes` rather than as ini options, because
`Config.set_main_option` runs values through ConfigParser interpolation: a `%`
in a database URL (a percent-encoded password, say) would raise, and the
version table name has no business being interpolatable at all.

Named `_alembic` with a leading underscore so `registry._bundled_descriptors`
skips it — it sits inside `src/modules/` but it is not a module.
"""

from alembic import context

config = context.config

connection = config.attributes.get("connection")
version_table = config.attributes.get("version_table")
if connection is None or version_table is None:
    raise RuntimeError(
        "modules/_alembic/env.py is driven by modules.migrate, which supplies "
        "'connection' and 'version_table' on the alembic config. It is not "
        "meant to be run by the alembic CLI."
    )

context.configure(
    connection=connection,
    target_metadata=None,
    version_table=version_table,
    render_as_batch=connection.dialect.name == "sqlite",
)

with context.begin_transaction():
    context.run_migrations()
