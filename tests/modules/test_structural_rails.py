"""Three rules that must not be review conventions.

Rail 2 is the one that would only ever fail in the field: a core migration
referencing a module's table works perfectly on a developer's machine, where
every module is present, and fails on the customer who did not buy it. Nobody
finds that in review, because on the machine doing the reviewing it works.

The rails are asserted against the code as written — by AST where the shape
matters and by text where the absence does — because each one is a claim about
migrations that have *already run on live installs* by the time it is wrong.
Fix the offending migration or model when a rail fails. Never the rail.
"""

from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
CORE_MIGRATIONS = ROOT / "alembic" / "versions"

#: Table-name prefixes owned by a module rather than by core. One entry per
#: module that owns schema; IRB Review owns none (its tables predate the module
#: system and live in the core chain), so it contributes no prefix here.
MODULE_PREFIXES = ("consent_",)


def _module_migration_files() -> list[tuple[str, list[pathlib.Path]]]:
    found = []
    for pkg in sorted((SRC / "modules").iterdir()):
        migrations = pkg / "migrations"
        if migrations.is_dir():
            found.append((pkg.name, sorted(migrations.glob("*.py"))))
    return found


def test_the_rails_have_something_to_check() -> None:
    """The failure this file was written to avoid is its own vacuity.

    Rails 1 and 3 pass trivially over an empty collection, so a refactor that
    moved or renamed `src/modules/*/migrations/` would turn three enforced
    rules into three green tests enforcing nothing. This is the guard on that.
    """
    found = _module_migration_files()
    assert [module for module, _ in found] == ["consent"]
    assert [len(files) for _, files in found] == [1]


def test_rail_1_module_tables_carry_their_module_prefix() -> None:
    """Two modules cannot collide, and a core migration touching a module's
    table is visible by name — which is what makes rail 2 a text search rather
    than a schema diff."""
    checked = 0
    for module_id, files in _module_migration_files():
        for path in files:
            for node in ast.walk(ast.parse(path.read_text())):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"create_table", "drop_table"}
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                ):
                    name = node.args[0].value
                    checked += 1
                    assert name.startswith(f"{module_id}_"), (
                        f"{path.name}: table {name!r} must start with "
                        f"{module_id!r} so it can never collide with another "
                        "module or be mistaken for a core table"
                    )
    assert checked, "no create_table/drop_table call was inspected"


def test_rail_2_no_core_migration_references_a_module_table() -> None:
    """A module may name a core row; core may never name a module's.

    The module may not be installed — and unlike every other rule here, the
    install where that is true is a customer's.
    """
    offenders = []
    for path in sorted(CORE_MIGRATIONS.glob("*.py")):
        text = path.read_text()
        for prefix in MODULE_PREFIXES:
            if prefix in text:
                offenders.append(f"{path.name} references {prefix}*")
    assert offenders == [], (
        "core migrations must never reference a module's tables — the module "
        f"may not be installed. Offenders: {offenders}"
    )


def test_rail_2b_no_core_model_declares_a_module_foreign_key() -> None:
    """The same rule one layer up. A `ForeignKey("consent_documents.id")` on a
    core model would emit against a table that need not exist, and SQLAlchemy
    would only find out at the first insert."""
    text = (SRC / "db" / "models.py").read_text()
    for prefix in MODULE_PREFIXES:
        assert f'ForeignKey("{prefix}' not in text
        assert f"ForeignKey('{prefix}" not in text


def test_rail_2c_no_core_model_declares_a_module_table() -> None:
    """A module's table declared in `db/models.py` would be created by
    `metadata.create_all` and by nothing else, so it would exist on installs
    that never enabled the module and be absent wherever create_all is not
    used. Ownership has to sit in exactly one chain."""
    text = (SRC / "db" / "models.py").read_text()
    for prefix in MODULE_PREFIXES:
        assert f'__tablename__ = "{prefix}' not in text


def test_rail_3_every_module_chain_has_its_own_version_table() -> None:
    from auth.roles import Module
    from modules.migrate import version_table_for

    seen = {version_table_for(m) for m in Module}
    assert len(seen) == len(list(Module)), "version tables must be distinct"
    assert "alembic_version" not in seen, (
        "a module must never write the core chain's version table"
    )


def test_rail_3b_a_module_chain_is_not_a_branch_of_the_core_chain() -> None:
    """Branches share one version table and need merge revisions — precisely
    the entanglement a separately-sellable module must not create. A module's
    first revision therefore has `down_revision = None`, and never a core
    revision id."""
    core_ids = {
        path.stem.split("_")[0] for path in CORE_MIGRATIONS.glob("*.py")
    }
    roots = 0
    for _, files in _module_migration_files():
        downs = {}
        for path in files:
            tree = ast.parse(path.read_text())
            for node in tree.body:
                if (
                    isinstance(node, ast.Assign)
                    and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id in {"revision", "down_revision"}
                    and isinstance(node.value, ast.Constant)
                ):
                    downs[node.targets[0].id] = node.value.value
        assert downs.get("down_revision") not in core_ids
        assert "revision" in downs, f"{path.name}: no revision id"
        roots += downs.get("down_revision") is None
    assert roots == 1, "a module chain has exactly one root revision"


def test_no_module_migration_ships_its_own_alembic_env() -> None:
    """A pack ships version scripts and nothing else. An `env.py` inside a pack
    is a way to reach the core chain — it is handed a connection and could
    stamp `alembic_version` with whatever it liked."""
    for _, files in _module_migration_files():
        assert not any(p.name in {"env.py", "alembic.ini"} for p in files)


def test_module_tables_are_never_dropped_outside_their_own_downgrade() -> None:
    """`deactivate` and `uninstall` must not drop tables. Same rule as
    documents-are-removed-never-deleted: data a determination relied on keeps
    its evidence, and retention — not deactivation — governs how long it is
    kept."""
    text = (SRC / "modules" / "activation.py").read_text()
    assert "drop_table" not in text
    assert "DROP TABLE" not in text.upper()
    assert "drop_all" not in text


def test_no_downgrade_module_exists() -> None:
    """The other half of the rule above, at the layer that could implement it.
    A product operation that ran a module's downgrades would contradict what
    the pack system promises: a module switched back on finds its data where it
    left it."""
    text = (SRC / "modules" / "migrate.py").read_text()
    assert "def downgrade_module" not in text
    assert "command.downgrade" not in text
