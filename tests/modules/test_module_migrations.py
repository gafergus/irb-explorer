"""Two chains, one database, and they never meet.

**A separate `version_table` per module, never an alembic branch.** Branches
share one version table and need merge revisions, which is exactly the
entanglement this design exists to avoid: a customer with Consent installed
and a customer without would be running different graphs through the same
`alembic_version` row, and every core migration would have to know which.
Separate tables mean the two chains have nothing to say to each other.

The single fact everything else rests on is
`test_the_core_chain_is_untouched`.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from auth.roles import Module
from modules.migrate import module_version, upgrade_module, version_table_for


def test_the_shared_env_is_on_disk_and_bundled() -> None:
    """alembic reads `env.py` off the filesystem, so it has to BE a file.

    In the frozen .app the rest of `modules/` lives inside the PYZ archive,
    where `__file__` names no real directory — hence `resource_root()` in
    `migrate.py` and the matching `datas` entry in the PyInstaller spec. This
    holds the two together: without the spec line, module migrations would
    work everywhere except the signed, notarized build, which is the most
    expensive place to discover it.
    """
    from pathlib import Path

    from modules.migrate import _SHARED_ENV

    assert (_SHARED_ENV / "env.py").is_file()
    spec = (Path(__file__).resolve().parents[2] / "IRB Explorer.spec").read_text()
    assert '("src/modules/_alembic", "src/modules/_alembic")' in spec


def test_each_module_gets_its_own_version_table() -> None:
    assert version_table_for(Module.CONSENT) == "alembic_version_consent"
    assert version_table_for(Module.IRB_REVIEW) == "alembic_version_irb_review"


def test_a_module_chain_applies(fake_module_descriptor, db_engine) -> None:
    upgrade_module(fake_module_descriptor)
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()
    assert module_version(Module.CONSENT) == "c001"


def test_the_core_chain_is_untouched(fake_module_descriptor, db_engine) -> None:
    """The single fact this whole design rests on."""
    with db_engine.connect() as conn:
        before = conn.execute(sa.text("select version_num from alembic_version")).scalar()
    upgrade_module(fake_module_descriptor)
    with db_engine.connect() as conn:
        after = conn.execute(sa.text("select version_num from alembic_version")).scalar()
    assert before == after
    assert after is not None


def test_the_core_chain_is_still_at_head_afterwards(fake_module_descriptor) -> None:
    """`alembic upgrade head` on core, after a module ran, is a no-op.

    Stronger than reading the version row: it puts core's own ScriptDirectory
    in front of the database and asks it whether there is anything left to do.
    A module revision that had leaked into `alembic_version` would make core's
    resolver fail to find it rather than quietly agree.
    """
    import os
    from pathlib import Path

    from alembic.config import Config

    from alembic import command

    upgrade_module(fake_module_descriptor)

    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(cfg, "head")


def test_a_module_table_names_an_actor_without_a_foreign_key(
    fake_module_descriptor, db_engine
) -> None:
    """Migration 0031's rule reaches module tables too.

    The plan for this task asked for an FK to `users.id` here. The tree
    overrules it: 0031 dropped every actor FK in the schema because all three
    things an FK can do on delete are wrong for attribution — RESTRICT refuses
    to delete the person, CASCADE destroys the record, SET NULL erases who
    made it. A module records an actor the same way core does: the id, plus
    the display name `attribution.actor_display_name` resolved for it then.
    """
    upgrade_module(fake_module_descriptor)
    inspector = sa.inspect(db_engine)
    columns = {c["name"] for c in inspector.get_columns("consent_documents")}
    assert {"created_by", "created_by_name"} <= columns
    referenced = {fk["referred_table"] for fk in inspector.get_foreign_keys("consent_documents")}
    assert "users" not in referenced


def test_deleting_the_actor_leaves_the_module_record_standing(
    fake_module_descriptor, db_engine, seeded_users
) -> None:
    """Why the FK is gone, demonstrated rather than asserted.

    A module table may still *name* a core row — that is the cross-chain
    reference the design permits — and because the name is a snapshot rather
    than a join, the record survives the account.
    """
    from attribution import actor_display_name
    from db.models import User
    from db.session import SessionLocal

    upgrade_module(fake_module_descriptor)
    actor = seeded_users["vendor"]
    with SessionLocal() as session:
        name = actor_display_name(session, actor)
    assert name

    documents = sa.table(
        "consent_documents",
        sa.column("id"),
        sa.column("title"),
        sa.column("created_by"),
        sa.column("created_by_name"),
    )
    with db_engine.begin() as conn:
        conn.execute(
            documents.insert().values(
                id="doc-1", title="Consent form", created_by=actor, created_by_name=name
            )
        )

    with SessionLocal() as session:
        session.delete(session.get(User, actor))
        session.commit()

    with db_engine.connect() as conn:
        row = conn.execute(
            sa.select(documents.c.created_by, documents.c.created_by_name)
        ).one()
    assert row.created_by == actor
    assert row.created_by_name == name


def test_upgrading_twice_is_a_no_op(fake_module_descriptor) -> None:
    upgrade_module(fake_module_descriptor)
    upgrade_module(fake_module_descriptor)
    assert module_version(Module.CONSENT) == "c001"


def test_a_module_with_no_migrations_dir_is_skipped(fake_bundled_descriptor) -> None:
    """IRB Review owns tables in the core chain and must not grow a second
    version table for them."""
    upgrade_module(fake_bundled_descriptor)
    assert module_version(Module.IRB_REVIEW) is None


def test_a_failing_migration_raises_and_never_records_the_revision_that_failed(
    failing_descriptor, db_engine
) -> None:
    """What a mid-chain failure must leave behind: a resumable state.

    The plan asked for "records nothing", and on SQLite that is not
    achievable — pysqlite opens an implicit transaction before DML but not
    before DDL, so an outer transaction here rolls back the version stamps and
    leaves the created tables standing. That is the *worse* failure: schema
    ahead of the version table means every retry dies on "table already
    exists" and the module can never finish installing.

    So the guarantee is the weaker true one, and it holds on both backends:
    the failed revision is never stamped, and what is stamped agrees with
    what is on disk.
    """
    with pytest.raises(RuntimeError, match="cannot apply"):
        upgrade_module(failing_descriptor)

    recorded = module_version(Module.CONSENT)
    assert recorded != "c002"
    on_disk = "consent_documents" in sa.inspect(db_engine).get_table_names()
    assert (recorded == "c001") == on_disk


def test_a_failed_module_upgrade_can_be_retried(failing_descriptor) -> None:
    """The consequence of the agreement above, and the reason to want it.

    A second attempt reaches the same broken revision and fails there. If the
    version table and the schema had drifted apart, this would instead fail in
    `c001` with "table consent_documents already exists" — a different error,
    and an install with no way forward.
    """
    with pytest.raises(RuntimeError, match="cannot apply"):
        upgrade_module(failing_descriptor)
    with pytest.raises(RuntimeError, match="cannot apply"):
        upgrade_module(failing_descriptor)


def test_a_migrations_path_with_spaces_still_resolves(
    spaced_module_descriptor, db_engine
) -> None:
    """Where a desktop pack actually installs.

    `~/Library/Application Support/IRB Explorer/modules/consent/migrations`
    has two spaces in it, and alembic's legacy `version_locations` parsing
    splits the option on spaces and commas — so without an explicit
    `path_separator` this resolves to four directories that do not exist. The
    test suite's own tmp paths have no spaces, which is exactly why this
    needs saying out loud.
    """
    assert " " in str(spaced_module_descriptor.migrations_dir)
    upgrade_module(spaced_module_descriptor)
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()
