"""Fixtures for the module system's tests.

`installed_root()` points at a real user directory on a developer's machine
(`~/Library/Application Support/IRB Explorer/modules` on macOS), so every test
in this package gets its own empty one. Without that, a developer who has
actually installed a module pack would watch "nothing is installed" tests fail
for a reason that has nothing to do with the code under test.
"""

from __future__ import annotations

import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def modules_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "installed-modules"
    root.mkdir()
    monkeypatch.setenv("MODULES_DIR", str(root))
    return root


@pytest.fixture(autouse=True)
def unset_baseline_entitlement() -> None:
    """Take back the entitlement `tests/conftest.py` seeds for every test.

    That seed models an install after first run, which is what every OTHER
    package needs — `app.py` mounts what is switched on, so without it every
    route test would be asking an unconfigured install for a product. This
    package is the one whose subject IS first run, entitlement and mounting,
    and a pre-seeded row would make its assertions vacuous in the quietest
    possible way: `ensure_first_run_entitlement` would find a row and correctly
    do nothing, and the tests asserting it had acted would be asserting the
    fixture's work.

    Deletes rather than disabling: "never decided" is the state a fresh install
    is in, and it is the state `entitlement_recorded` exists to tell apart from
    "decided against".
    """
    import sqlalchemy as sa

    from db.session import get_engine

    with get_engine().begin() as conn:
        conn.execute(sa.text("DELETE FROM module_entitlements"))


@pytest.fixture
def extra_catalog_module(modules_root: Path):
    """A catalog naming a module this release has never heard of.

    The vendor's whole reason for a catalog URL: announce a product without
    shipping a release. Written to the CACHE file `modules.catalog` prefers, so
    the test exercises the refresh path's output rather than editing the
    release's own committed catalog.
    """
    import yaml

    from modules.catalog import BUNDLED_CATALOG

    bundled = yaml.safe_load(BUNDLED_CATALOG.read_text())["modules"]
    (modules_root / ".catalog.yaml").write_text(
        yaml.safe_dump(
            {
                "modules": bundled
                + [{"id": "billing", "name": "Billing", "description": "Not yet."}]
            }
        )
    )
    return "billing"


@pytest.fixture
def install_fake_module(modules_root: Path) -> Callable[..., Path]:
    """Write a minimal module package into `installed_root()/<id>/`.

    This is the shape a real pack has to take: a package exposing a single
    `DESCRIPTOR`, importing the descriptor types from the host. Nothing about
    the fake is special-cased in the registry.

    ``declared_id`` defaults to ``module_id`` -- the honest pack, filed under
    the id it claims. Passing a different value is what lets a test build the
    dishonest one: a directory named ``irb_review`` whose ``DESCRIPTOR.id`` is
    actually ``Module.CONSENT``. Without this parameter every fake this helper
    ever wrote had `id == directory name` by construction, which is exactly
    why `registry._load_installed`'s mismatch guard had nothing that could
    catch its own removal.

    ``skip_init`` writes the directory with no `__init__.py` at all, for
    exercising the "not even a package" branch.
    """

    def _install(
        module_id: str,
        *,
        display_name: str | None = None,
        declared_id: str | None = None,
        skip_init: bool = False,
    ) -> Path:
        pkg = modules_root / module_id
        pkg.mkdir(parents=True, exist_ok=True)
        if skip_init:
            return pkg
        id_value = declared_id or module_id
        (pkg / "__init__.py").write_text(
            textwrap.dedent(
                f'''
                """A fake installed module, written by tests/modules/conftest.py."""

                from fastapi import APIRouter

                from auth.roles import Module
                from modules import ModuleDescriptor, NavEntry

                DESCRIPTOR = ModuleDescriptor(
                    id=Module("{id_value}"),
                    display_name="{display_name or module_id}",
                    routers=[APIRouter(prefix="/api/{module_id}")],
                    nav=[NavEntry(label="{display_name or module_id}",
                                  path="/{module_id}")],
                )
                '''
            ).lstrip()
        )
        return pkg

    return _install


@pytest.fixture
def fake_installed_module(install_fake_module: Callable[..., Path]) -> Path:
    """Consent, installed but bundled nowhere — the desktop pack case."""
    return install_fake_module("consent")


#: The one-revision chain a module pack ships. `created_by` carries a
#: `users.id` and deliberately carries NO foreign key to it: migration 0031
#: dropped every actor FK in the schema and put an attribution snapshot
#: (`*_name`) beside each actor id instead, so deleting a person stops meaning
#: "destroy the record of what they did". A module table added after 0031
#: follows 0031 — resolve the name through `src/attribution.py`.
_C001 = '''
"""consent_documents — the first revision of a module's own chain.

Revision ID: c001
Revises:
"""

import sqlalchemy as sa

from alembic import op

revision = "c001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "consent_documents",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("created_by_name", sa.String(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("consent_documents")
'''

#: A second revision that cannot apply. Paired with `_C001` so the failure
#: lands *after* a revision that succeeded — the only arrangement in which
#: "records nothing" says anything at all, since a one-revision chain leaves
#: the version table empty whether or not the upgrade ran under a transaction.
_C002_FAILING = '''
"""A revision that raises.

Revision ID: c002
Revises: c001
"""

revision = "c002"
down_revision = "c001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    raise RuntimeError("this module migration cannot apply")


def downgrade() -> None:
    pass
'''

#: The same revision, from the vendor's next pack — the one that works. Written
#: over `_C002_FAILING` in place, because a fixed pack is the *same* chain with
#: the same revision id, not a new one: resuming has to mean re-running `c002`,
#: not routing around it.
_C002_FIXED = '''
"""A revision that applies.

Revision ID: c002
Revises: c001
"""

import sqlalchemy as sa

from alembic import op

revision = "c002"
down_revision = "c001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "consent_signatures",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("document_id", sa.String(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("consent_signatures")
'''


def _write_chain(directory: Path, scripts: dict[str, str]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name, body in scripts.items():
        (directory / f"{name}.py").write_text(body.lstrip())
    return directory


def _descriptor(module_id: str, migrations_dir: Path | None):
    from auth.roles import Module
    from modules import ModuleDescriptor

    return ModuleDescriptor(
        id=Module(module_id),
        display_name=module_id,
        migrations_dir=migrations_dir,
    )


@pytest.fixture
def db_engine():
    """The engine the app itself uses, pointed at this test's database.

    `db.session.get_engine()` rather than a fresh `create_engine`: a module's
    chain has to run against the same pool as everything else, or a SQLite
    assertion would be about a second handle on the same file.
    """
    from db.session import get_engine

    return get_engine()


@pytest.fixture
def fake_module_descriptor(tmp_path: Path):
    """A module that owns one table, with its version scripts on disk."""
    return _descriptor(
        "consent", _write_chain(tmp_path / "consent-migrations", {"c001": _C001})
    )


@pytest.fixture
def spaced_module_descriptor(tmp_path: Path):
    """The same module, installed where a real desktop pack actually lands.

    `~/Library/Application Support/IRB Explorer/modules/...` has spaces in it,
    and alembic's legacy `version_locations` parsing splits on them.
    """
    return _descriptor(
        "consent",
        _write_chain(
            tmp_path / "Application Support" / "IRB Explorer" / "migrations",
            {"c001": _C001},
        ),
    )


@pytest.fixture
def fake_bundled_descriptor():
    """A bundled module whose tables live in the CORE chain — `migrations_dir`
    is None, exactly as `modules/irb_review.py` declares it."""
    return _descriptor("irb_review", None)


@pytest.fixture
def failing_descriptor(tmp_path: Path):
    return _descriptor(
        "consent",
        _write_chain(
            tmp_path / "failing-migrations", {"c001": _C001, "c002": _C002_FAILING}
        ),
    )


@pytest.fixture
def seeded_admin(seeded_users: dict[str, str]) -> str:
    """A real `users.id` to act as. `activation` writes audit rows and calls
    `set_enabled`, which resolves an attribution snapshot through
    `attribution.actor_display_name` — an invented id would record a blank
    name and prove nothing about the column that exists to hold one."""
    return seeded_users["admin"]


class _FailingPack:
    """The installed pack, plus the vendor shipping a fix for it.

    `repair()` overwrites `c002` with a revision that applies, which is what a
    corrected pack actually is: the same chain, the same revision id, a
    different body. Tests that only need the failure ignore it.
    """

    def __init__(self, descriptor) -> None:
        self.descriptor = descriptor

    def repair(self) -> None:
        assert self.descriptor.migrations_dir is not None
        (self.descriptor.migrations_dir / "c002.py").write_text(_C002_FIXED.lstrip())


@pytest.fixture
def failing_installed_module(
    failing_descriptor, monkeypatch: pytest.MonkeyPatch
) -> _FailingPack:
    """Consent, present but carrying a chain whose second revision raises.

    This is the one place a double is unavoidable. `activate` asks
    `discover()` for the descriptor, and the real bundled Consent's chain
    applies cleanly — which is the point of it. Patching the lookup is
    therefore how a *failing* migration gets in front of the activation
    ordering at all; discovery itself has its own tests in
    `test_registry.py`, and nothing here is asserting anything about it.
    """
    from auth.roles import Module

    monkeypatch.setattr(
        "modules.activation.discover",
        lambda: {Module.CONSENT: failing_descriptor},
    )
    return _FailingPack(failing_descriptor)


@pytest.fixture(autouse=True)
def _drop_module_tables():
    """Take a module's chain back off the database between tests.

    Only Postgres needs this — `isolated_database` gives SQLite a fresh file
    per test but keeps ONE Postgres database and truncates it, and truncation
    does not drop a table a module migration created. Without it the second
    test to call `upgrade_module` would find `alembic_version_consent` already
    at head and silently skip the work it was written to observe.
    """
    yield
    import sqlalchemy as sa

    from db.session import get_engine

    engine = get_engine()
    present = set(sa.inspect(engine).get_table_names())
    with engine.begin() as conn:
        for table in (
            "consent_signatures",
            "consent_documents",
            "alembic_version_consent",
        ):
            if table in present:
                conn.execute(sa.text(f'DROP TABLE "{table}"'))
