# Module System and the Consent Shell — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make modules separately sellable — installed like ML packs on the desktop, delivered by an image update in the container, switched on by the vendor tier — and prove the seam with a Consent shell that actually installs.

**Architecture:** A module is active only when **its code is present** and **it is entitled**; those are two facts with two mechanisms, which is what lets one design serve both deployments. A module is a *descriptor* (id, routers, nav, migrations dir), so IRB Review's code never moves on disk. Each module owns its tables, carrying its own alembic version scripts run under **its own `version_table`** — separate chains, never a branch. Activation runs migrations first and flips entitlement last, so the commit point is the flip.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, pytest; React 18 + TypeScript.

**Spec:** `docs/superpowers/specs/2026-09-03-identity-and-module-roles-design.md` (§7, §8)

**Depends on:** `docs/superpowers/plans/2026-09-03-identity-and-mock-idp.md` must be complete — this plan uses `Module`, `ModuleRole` and `require_module_admin` from it.

## Global Constraints

- **Python 3.12.** Type hints everywhere. Functions under 100 lines.
- **Flat `src/` layout**, `PYTHONPATH=src`. Never create `src/irb_explorer/`.
- **Audit gateway.** Every `audit_events` row goes through `src/audit/log.py::record_event`.
- **New audit payload keys must be classified** in `REVIEWED_SAFE_KEYS` (`src/audit/redact.py`) or a structural test fails.
- **New audit event types:** `module.installed`, `module.enabled`, `module.disabled`, `module.migration_failed`, `module.uninstalled`.
- **Migration numbering:** this plan adds exactly one *core* migration, `0029_module_entitlements`, chained after `0028_identity_and_module_roles`. Module migrations are NOT in the core chain and NOT numbered in that sequence.
- **Module table names are prefixed with the module id** (`consent_*`). Enforced by a structural test in Task 6.
- **No core → module foreign key, ever.** A module may reference `users`; core may never reference a module table.
- **Module tables are never dropped on disable or uninstall.**
- **`Module` enum values:** `irb_review`, `consent` — already defined in `src/auth/roles.py` by the identity plan. Do not redefine.
- **Run the suite as** `PYTHONPATH=src .venv/bin/pytest -q`.

---

## File Structure

**Created:**

| Path | Responsibility |
|---|---|
| `alembic/versions/0029_module_entitlements.py` | The entitlement table |
| `src/modules/__init__.py` | `ModuleDescriptor`, `NavEntry` |
| `src/modules/registry.py` | Discover descriptors from both roots; which are active |
| `src/modules/entitlement.py` | Read/write `module_entitlements` |
| `src/modules/migrate.py` | Run a module's own alembic chain under its own version table |
| `src/modules/activation.py` | install → migrate → enable, in that order |
| `src/modules/_alembic/env.py` | The one shared alembic env every module uses |
| `src/modules/irb_review.py` | IRB Review's descriptor, pointing at code where it already is |
| `src/modules/consent/__init__.py` | The Consent shell descriptor |
| `src/modules/consent/api.py` | One router, one placeholder endpoint |
| `src/modules/consent/migrations/c001_consent_shell.py` | `consent_documents` |
| `src/api/admin/modules.py` | List / install / enable / disable / uninstall |
| `tests/modules/` | `test_pack_safety.py`, `test_registry.py`, `test_module_migrations.py`, `test_activation.py`, `test_structural_rails.py`, `test_consent_shell.py` |
| `frontend/src/api/modules.ts`, `frontend/src/pages/admin/ModulesTab.tsx` | |

**Modified:** `src/mlpacks/store.py` (Task 1), `src/app.py`, `src/api/admin/__init__.py`, `src/audit/redact.py`, `frontend/src/pages/AdminPage.tsx`, `frontend/src/pages/LandingPage.tsx`.

---

### Task 1: Validate before replace — the pack installer

**Files:**
- Modify: `src/mlpacks/store.py:210-233` (`_install_archive`)
- Test: `tests/modules/test_pack_safety.py`

**Interfaces:**
- Consumes: nothing.
- Produces: no signature change. `_install_archive(spec, archive)` keeps its shape; only the order of operations changes.

**Why this is first.** `_install_archive` currently `rmtree`s the existing pack *before* extracting, so a rejected archive destroys a working install. That already cost a working `embed-bge-small` — a user fed it a `.json.gz`, `_extract` raised `unrecognised archive`, and the pack directory was already gone. Under this plan the same code path installs **modules**, where the blast radius is a whole product rather than a model file. It is a prerequisite, not a follow-up.

- [ ] **Step 1: Write the failing test**

```python
# tests/modules/test_pack_safety.py
"""A rejected install must leave the working install alone.

Reproduces a real incident: an admin fed a `.kbbundle.json.gz` to the
Components tab, `_extract` raised "unrecognised archive", and the working
embedding pack was already deleted -- because the old code removed the
destination before it ever looked at the archive. The pack directory was left
holding nothing but `error.txt`.
"""

import tarfile

import pytest

from mlpacks import store
from mlpacks.models import PackSpec
from mlpacks.paths import complete_marker, pack_dir


@pytest.fixture
def spec():
    return PackSpec(
        id="demo-pack",
        version="1.0.0",
        url=None,
        sha256=None,
        import_check="demo_module",
    )


def _good_archive(tmp_path, name="good.tar.gz"):
    payload = tmp_path / "demo_module"
    payload.mkdir(exist_ok=True)
    (payload / "__init__.py").write_text("VALUE = 1\n")
    archive = tmp_path / name
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(payload, arcname="demo_module")
    return archive


def test_a_good_install_works(spec, tmp_path):
    store.install_from_file(spec, _good_archive(tmp_path))
    assert store.is_installed(spec)


def test_a_rejected_archive_leaves_the_working_pack_intact(spec, tmp_path):
    """The incident, as a test."""
    store.install_from_file(spec, _good_archive(tmp_path))
    assert store.is_installed(spec)

    not_an_archive = tmp_path / "TU HRPP Policies.kbbundle.json.gz"
    not_an_archive.write_bytes(b'{"bundle_version": 1}')

    with pytest.raises(Exception):
        store.install_from_file(spec, not_an_archive)

    assert store.is_installed(spec), "the working pack was destroyed by a failed install"
    assert (pack_dir(spec) / "demo_module" / "__init__.py").read_text() == "VALUE = 1\n"


def test_an_archive_failing_layout_verification_also_leaves_it_intact(spec, tmp_path):
    """Rejection at `_verify_layout` is later than rejection at `_extract`,
    and must be just as harmless."""
    store.install_from_file(spec, _good_archive(tmp_path))

    wrong = tmp_path / "wrong.tar.gz"
    junk = tmp_path / "not_demo_module"
    junk.mkdir()
    (junk / "x.py").write_text("")
    with tarfile.open(wrong, "w:gz") as tar:
        tar.add(junk, arcname="not_demo_module")

    with pytest.raises(Exception):
        store.install_from_file(spec, wrong)

    assert store.is_installed(spec)


def test_a_successful_reinstall_replaces_the_old_tree(spec, tmp_path):
    """Validate-before-replace must not turn into never-replace."""
    store.install_from_file(spec, _good_archive(tmp_path))

    payload = tmp_path / "demo_module"
    (payload / "__init__.py").write_text("VALUE = 2\n")
    second = tmp_path / "second.tar.gz"
    with tarfile.open(second, "w:gz") as tar:
        tar.add(payload, arcname="demo_module")

    store.install_from_file(spec, second)
    assert (pack_dir(spec) / "demo_module" / "__init__.py").read_text() == "VALUE = 2\n"


def test_no_staging_directory_survives_a_failure(spec, tmp_path):
    """A half-extracted 800 MB pack would still eat the user's disk."""
    store.install_from_file(spec, _good_archive(tmp_path))
    bad = tmp_path / "bad.gz"
    bad.write_bytes(b"nope")
    with pytest.raises(Exception):
        store.install_from_file(spec, bad)
    leftovers = [p.name for p in pack_dir(spec).parent.iterdir() if ".staging" in p.name]
    assert leftovers == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_pack_safety.py -q`
Expected: FAIL — `test_a_rejected_archive_leaves_the_working_pack_intact` fails with "the working pack was destroyed by a failed install"

- [ ] **Step 3: Write minimal implementation**

Replace `_install_archive` in `src/mlpacks/store.py`:

```python
def _install_archive(spec: PackSpec, archive: Path) -> None:
    """Extract and validate into staging, then swap.

    The old order was destroy-then-extract, which meant any rejection -- a
    checksum mismatch, an unrecognised archive, a wrong layout -- destroyed a
    working install. An admin who fed the Components tab the wrong file lost a
    working embedding pack and was left with an `error.txt`. Nothing about
    extracting first is harder; the old order simply had no reason.
    """
    if spec.sha256:
        digest = _sha256(archive)
        if digest != spec.sha256:
            raise PackIntegrityError(
                f"checksum mismatch for {spec.id}: expected {spec.sha256[:12]}…, "
                f"got {digest[:12]}…"
            )

    dest = pack_dir(spec)
    staging = dest.with_name(dest.name + ".staging")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        _extract(archive, staging)
        _prune_mac_cruft(staging)
        _verify_layout(spec, staging)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    # Only now is the existing install touched. The window between these two
    # lines is the only moment a pack is absent, and nothing can fail in it.
    previous = dest.with_name(dest.name + ".previous")
    shutil.rmtree(previous, ignore_errors=True)
    if dest.exists():
        dest.rename(previous)
    staging.rename(dest)
    shutil.rmtree(previous, ignore_errors=True)

    complete_marker(spec).write_text("ok")
    _clear_error(spec)
```

Note `_verify_layout` calls `_flatten_single_wrapper`, which mutates the tree it is given — pointing it at `staging` is correct and needs no change.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_pack_safety.py tests/mlpacks/ -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/mlpacks/store.py tests/modules/test_pack_safety.py
git commit -m "Stop a rejected install from destroying the working one"
```

---

### Task 2: Migration 0029 and the entitlement store

**Files:**
- Create: `alembic/versions/0029_module_entitlements.py`, `src/modules/entitlement.py`
- Modify: `src/db/models.py`
- Test: `tests/modules/test_entitlement.py`

**Interfaces:**
- Consumes: `Module` from `src/auth/roles.py`.
- Produces: ORM `ModuleEntitlement`; functions `is_enabled(module) -> bool`, `enabled_modules() -> set[Module]`, `set_enabled(module, *, enabled, actor_id, version=None) -> None`.

- [ ] **Step 1: Write the failing test**

```python
# tests/modules/test_entitlement.py
"""Entitlement is a row, and nothing is checked at runtime but the row.

No licence keys and no phone-home: enabling a module is the vendor tier's
action, and that IS the commercial control.
"""

from auth.roles import Module
from modules.entitlement import enabled_modules, is_enabled, set_enabled


def test_a_module_is_disabled_until_someone_enables_it():
    """Absence of a row means off. A product nobody bought must not default
    to on because a migration created a row with a default."""
    assert is_enabled(Module.CONSENT) is False


def test_enabling_and_disabling_round_trips(seeded_admin):
    set_enabled(Module.CONSENT, enabled=True, actor_id=seeded_admin)
    assert is_enabled(Module.CONSENT) is True
    set_enabled(Module.CONSENT, enabled=False, actor_id=seeded_admin)
    assert is_enabled(Module.CONSENT) is False


def test_enabled_modules_lists_only_the_live_ones(seeded_admin):
    set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=seeded_admin)
    set_enabled(Module.CONSENT, enabled=True, actor_id=seeded_admin)
    set_enabled(Module.CONSENT, enabled=False, actor_id=seeded_admin)
    assert enabled_modules() == {Module.IRB_REVIEW}


def test_enabling_records_who_and_when(seeded_admin):
    from db.models import ModuleEntitlement
    from db.session import session_scope

    set_enabled(Module.CONSENT, enabled=True, actor_id=seeded_admin, version="0.1.0")
    with session_scope() as s:
        row = s.get(ModuleEntitlement, "consent")
    assert row.enabled_by == seeded_admin
    assert row.enabled_at is not None
    assert row.version == "0.1.0"


def test_a_bundled_module_records_no_version(seeded_admin):
    """`version` is the installed pack's version; IRB Review never installs."""
    from db.models import ModuleEntitlement
    from db.session import session_scope

    set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=seeded_admin)
    with session_scope() as s:
        assert s.get(ModuleEntitlement, "irb_review").version is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_entitlement.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'modules.entitlement'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/db/models.py`:

```python
class ModuleEntitlement(Base):
    """Whether a module is switched on. Separate from identity on purpose.

    Migration 0029 rather than 0028: identity and entitlement answer different
    questions, and one must be revertible without the other.
    """

    __tablename__ = "module_entitlements"

    module: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: The installed pack version; null for a bundled module, which never
    #: installs and therefore has no version of its own to record.
    version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    enabled_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True
    )
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
```

The migration creates that table and inserts nothing:

```python
# alembic/versions/0029_module_entitlements.py
"""Whether a module is switched on.

No seed row for irb_review. Absence means off, and the install's first admin
enables it -- a migration that switched something on would make "enabled" mean
"nobody turned it off yet", which is a different and much weaker fact.

Revision ID: 0029_module_entitlements
Revises: 0028_identity_and_module_roles
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0029_module_entitlements"
down_revision = "0028_identity_and_module_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "module_entitlements",
        sa.Column("module", sa.String(32), primary_key=True),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("version", sa.String(32), nullable=True),
        sa.Column("enabled_by", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("enabled_at", sa.DateTime, nullable=True),
    )


def downgrade() -> None:
    op.drop_table("module_entitlements")
```

`src/modules/entitlement.py` implements the three functions over that table.

**Note for Task 8:** a fresh install has IRB Review disabled. First-run setup (identity plan Task 9) must call `set_enabled(Module.IRB_REVIEW, enabled=True, ...)` when it creates the first admin, or the app ships with nothing mounted.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_entitlement.py -q`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add alembic/versions/0029_module_entitlements.py src/db/models.py src/modules/entitlement.py tests/modules/test_entitlement.py
git commit -m "Make a module's switch a row, and absence mean off"
```

---

### Task 3: The descriptor and the registry

**Files:**
- Create: `src/modules/__init__.py`, `src/modules/registry.py`, `src/modules/irb_review.py`
- Test: `tests/modules/test_registry.py`

**Interfaces:**
- Consumes: `Module` (`auth.roles`), `enabled_modules` (Task 2).
- Produces:
  - `ModuleDescriptor(id, display_name, routers, nav, migrations_dir)`
  - `NavEntry(label: str, path: str)`
  - `discover() -> dict[Module, ModuleDescriptor]` — bundled root first, then installed
  - `active() -> dict[Module, ModuleDescriptor]` — discovered AND entitled
  - `installed_root() -> Path` — `<data dir>/modules/`

- [ ] **Step 1: Write the failing test**

```python
# tests/modules/test_registry.py
"""Code presence and entitlement are two facts. A module is active only when
both hold -- which is what lets a pack install on the desktop and an image
update deliver the same module in a container."""

from auth.roles import Module
from modules.entitlement import set_enabled
from modules.registry import active, discover, installed_root


def test_irb_review_is_discovered_without_being_installed():
    """It is bundled: its code is always present, switched on or off. Its
    descriptor points at src/review, src/triage and the rest where they
    already are -- extracting a module system must cost zero file moves."""
    assert Module.IRB_REVIEW in discover()


def test_discovery_is_not_entitlement():
    """The bug this separation prevents: shipping code and having it live."""
    assert Module.IRB_REVIEW in discover()
    assert Module.IRB_REVIEW not in active()


def test_an_entitled_module_becomes_active(seeded_admin):
    set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=seeded_admin)
    assert Module.IRB_REVIEW in active()


def test_an_entitled_module_with_no_code_is_not_active(seeded_admin):
    """Entitlement alone cannot mount what is not there.

    This is the container case in reverse: an operator enables Consent before
    the image carrying it has been deployed. The right answer is "not active",
    not a crash at request time.
    """
    set_enabled(Module.CONSENT, enabled=True, actor_id=seeded_admin)
    assert Module.CONSENT not in discover()
    assert Module.CONSENT not in active()


def test_an_installed_module_is_discovered(fake_installed_module):
    """`<data dir>/modules/` is the desktop route; a mounted volume is the
    container route. Both end in the same state."""
    assert Module.CONSENT in discover()


def test_a_bundled_module_wins_over_an_installed_one(fake_installed_module):
    """If a release starts bundling what a customer had installed, the
    release's copy is the supported one."""
    descriptors = discover()
    assert descriptors[Module.IRB_REVIEW].migrations_dir is None


def test_installed_root_is_under_the_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert installed_root() == tmp_path / "modules"
```

Add a `fake_installed_module` fixture to `tests/conftest.py` writing a minimal descriptor package into `installed_root()/consent/`.

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_registry.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'modules.registry'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/modules/__init__.py
"""What a module *is*, at the code level.

A descriptor, not a directory. IRB Review's descriptor points at `src/review`,
`src/triage`, `src/kb` and the rest exactly where they already sit — extracting
a module system from a one-module app is only affordable if it costs zero file
moves, and a descriptor buys the seam without the churn.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter

from auth.roles import Module


@dataclass(frozen=True, slots=True)
class NavEntry:
    label: str
    path: str


@dataclass(frozen=True, slots=True)
class ModuleDescriptor:
    id: Module
    display_name: str
    routers: list[APIRouter] = field(default_factory=list)
    nav: list[NavEntry] = field(default_factory=list)
    #: None for a module that owns no tables. Bundled modules that predate the
    #: module system own tables in the *core* chain and so pass None here.
    migrations_dir: Path | None = None
```

`src/modules/registry.py` implements `discover()` — importing `src/modules/*.py` and `src/modules/*/` for bundled descriptors, then each `installed_root()/<id>/` package, bundled winning on conflict — and `active()` as `discover()` filtered by `enabled_modules()`.

`src/modules/irb_review.py` builds the IRB Review descriptor from the routers already defined in `src/api/`, with `migrations_dir=None` because its tables live in the core chain and always have.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_registry.py -q`
Expected: PASS (7 tests)

- [ ] **Step 5: Commit**

```bash
git add src/modules/ tests/modules/test_registry.py tests/conftest.py
git commit -m "Describe a module without moving a line of its code"
```

---

### Task 4: Module-owned migrations

**Files:**
- Create: `src/modules/_alembic/env.py`, `src/modules/migrate.py`
- Test: `tests/modules/test_module_migrations.py`

**Interfaces:**
- Consumes: `ModuleDescriptor` (Task 3).
- Produces: `upgrade_module(descriptor) -> None`, `module_version(module) -> str | None`, `version_table_for(module) -> str` (returns `alembic_version_<module>`).

**Verified before writing this task** (2026-09-03, against a real core-chain SQLite database): a module chain applied under `alembic_version_consent`; core `alembic_version` unchanged; a module table's FK to `users.id` worked; core `upgrade head` afterward was a no-op; module downgrade dropped only its own table.

- [ ] **Step 1: Write the failing test**

```python
# tests/modules/test_module_migrations.py
"""Two chains, one database, and they never meet.

Separate `version_table`s, never an alembic branch: branches share one version
table and need merge revisions, which is exactly the entanglement to avoid.
"""

import sqlalchemy as sa

from auth.roles import Module
from modules.migrate import module_version, upgrade_module, version_table_for


def test_each_module_gets_its_own_version_table():
    assert version_table_for(Module.CONSENT) == "alembic_version_consent"
    assert version_table_for(Module.IRB_REVIEW) == "alembic_version_irb_review"


def test_a_module_chain_applies(fake_module_descriptor, db_engine):
    upgrade_module(fake_module_descriptor)
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()
    assert module_version(Module.CONSENT) == "c001"


def test_the_core_chain_is_untouched(fake_module_descriptor, db_engine):
    """The single fact this whole design rests on."""
    with db_engine.connect() as c:
        before = c.execute(sa.text("select version_num from alembic_version")).scalar()
    upgrade_module(fake_module_descriptor)
    with db_engine.connect() as c:
        after = c.execute(sa.text("select version_num from alembic_version")).scalar()
    assert before == after


def test_a_module_table_may_reference_a_core_table(fake_module_descriptor, db_engine):
    """A module may point at `users`. Core may never point back -- that rail
    is Task 6."""
    upgrade_module(fake_module_descriptor)
    fks = sa.inspect(db_engine).get_foreign_keys("consent_documents")
    assert any(fk["referred_table"] == "users" for fk in fks)


def test_upgrading_twice_is_a_no_op(fake_module_descriptor, db_engine):
    upgrade_module(fake_module_descriptor)
    upgrade_module(fake_module_descriptor)
    assert module_version(Module.CONSENT) == "c001"


def test_a_module_with_no_migrations_dir_is_skipped(fake_bundled_descriptor):
    """IRB Review owns tables in the core chain and must not grow a second
    version table for them."""
    upgrade_module(fake_bundled_descriptor)
    assert module_version(Module.IRB_REVIEW) is None


def test_a_failing_migration_raises_and_records_nothing(failing_descriptor, db_engine):
    import pytest

    with pytest.raises(Exception):
        upgrade_module(failing_descriptor)
    assert module_version(Module.CONSENT) is None
```

Add `db_engine`, `fake_module_descriptor`, `fake_bundled_descriptor` and `failing_descriptor` fixtures to `tests/conftest.py`.

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_module_migrations.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'modules.migrate'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/modules/_alembic/env.py
"""The one alembic env every module shares.

A module pack ships version scripts and nothing else -- no alembic plumbing to
get wrong, and no way for a pack to reach the core chain. `version_table` is
the load-bearing option: it is what keeps a module's chain from ever meeting
the core one.
"""

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config
version_table = config.get_main_option("module_version_table")

connectable = engine_from_config(
    {"sqlalchemy.url": config.get_main_option("sqlalchemy.url")},
    prefix="sqlalchemy.",
    poolclass=pool.NullPool,
)
with connectable.connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=None,
        version_table=version_table,
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()
```

```python
# src/modules/migrate.py
"""Run a module's own alembic chain, under its own version table."""

from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from auth.roles import Module
from config import get_settings
from modules import ModuleDescriptor

_SHARED_ENV = Path(__file__).parent / "_alembic"


def version_table_for(module: Module) -> str:
    return f"alembic_version_{module.value}"


def _config_for(descriptor: ModuleDescriptor) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_SHARED_ENV))
    cfg.set_main_option("version_locations", str(descriptor.migrations_dir))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    cfg.set_main_option("module_version_table", version_table_for(descriptor.id))
    return cfg


def upgrade_module(descriptor: ModuleDescriptor) -> None:
    """No-op for a module that owns no tables."""
    if descriptor.migrations_dir is None:
        return
    command.upgrade(_config_for(descriptor), "head")


def module_version(module: Module) -> str | None:
    """The recorded head of this module's chain, or None if it never ran."""
    engine = sa.create_engine(get_settings().database_url)
    table = version_table_for(module)
    if not sa.inspect(engine).has_table(table):
        return None
    with engine.connect() as conn:
        return conn.execute(sa.text(f"select version_num from {table}")).scalar()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_module_migrations.py -q`
Expected: PASS (7 tests)

- [ ] **Step 5: Commit**

```bash
git add src/modules/_alembic/ src/modules/migrate.py tests/modules/test_module_migrations.py tests/conftest.py
git commit -m "Give each module a chain of its own that never meets the core"
```

---

### Task 5: Activation order, and what removal does not do

**Files:**
- Create: `src/modules/activation.py`
- Modify: `src/audit/redact.py`
- Test: `tests/modules/test_activation.py`

**Interfaces:**
- Consumes: `upgrade_module`, `module_version` (Task 4), `set_enabled` (Task 2), `discover` (Task 3).
- Produces: `activate(module, *, actor_id, version=None) -> None`, `deactivate(module, *, actor_id) -> None`, `uninstall(module, *, actor_id) -> None`.

- [ ] **Step 1: Write the failing test**

```python
# tests/modules/test_activation.py
"""Install code, run migrations, THEN flip the switch.

The flip is the commit point. A migration that fails leaves the module
inactive rather than the app broken -- which is the whole answer to "two
chains can leave a database half-migrated": the half-migrated state is never
a state the application runs in.
"""

import pytest
import sqlalchemy as sa

from auth.roles import Module
from modules.activation import activate, deactivate, uninstall
from modules.entitlement import is_enabled
from modules.migrate import module_version


def test_activation_migrates_before_it_enables(fake_installed_module, seeded_admin, db_engine):
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()
    assert is_enabled(Module.CONSENT) is True


def test_a_failing_migration_leaves_the_module_off(failing_installed_module, seeded_admin):
    """And the app still serving. This is the case that justifies the ordering
    and the one that would otherwise be found at a customer site."""
    with pytest.raises(Exception):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert is_enabled(Module.CONSENT) is False


def test_a_failing_activation_is_audited(failing_installed_module, seeded_admin):
    from db.models import AuditEvent
    from db.session import session_scope

    with pytest.raises(Exception):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    with session_scope() as s:
        kinds = [e.event_type for e in s.query(AuditEvent).all()]
    assert "module.migration_failed" in kinds


def test_deactivation_leaves_the_tables_alone(fake_installed_module, seeded_admin, db_engine):
    """Same rule as documents-are-removed-never-deleted: data a determination
    relied on keeps its evidence. Retention governs how long anything is kept,
    not deactivation."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    deactivate(Module.CONSENT, actor_id=seeded_admin)
    assert is_enabled(Module.CONSENT) is False
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()


def test_uninstall_leaves_tables_and_the_version_row(fake_installed_module, seeded_admin, db_engine):
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    uninstall(Module.CONSENT, actor_id=seeded_admin)
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()
    assert module_version(Module.CONSENT) == "c001"


def test_reinstalling_resumes_rather_than_restarting(fake_installed_module, seeded_admin):
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    uninstall(Module.CONSENT, actor_id=seeded_admin)
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert module_version(Module.CONSENT) == "c001"


def test_reinstalling_an_older_version_is_refused(fake_installed_module, seeded_admin):
    """Silently downgrading a customer's schema is how data disappears."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.2.0")
    with pytest.raises(ValueError, match="older"):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")


def test_enabling_and_disabling_are_audited(fake_installed_module, seeded_admin):
    from db.models import AuditEvent
    from db.session import session_scope

    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    deactivate(Module.CONSENT, actor_id=seeded_admin)
    with session_scope() as s:
        kinds = [e.event_type for e in s.query(AuditEvent).all()]
    assert "module.enabled" in kinds
    assert "module.disabled" in kinds
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_activation.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'modules.activation'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/modules/activation.py
"""The order is the design.

Code present -> migrations applied -> entitlement flipped. Nothing that can
fail happens after the flip, so "enabled" always means "ready", and a failure
always means "off".
"""

from __future__ import annotations

from audit.log import record_event
from auth.roles import Module
from modules.entitlement import current_version, set_enabled
from modules.migrate import upgrade_module
from modules.registry import discover


def activate(module: Module, *, actor_id: str, version: str | None = None) -> None:
    descriptor = discover().get(module)
    if descriptor is None:
        raise ValueError(f"{module.value}: no code is installed for this module")

    installed = current_version(module)
    if version and installed and _is_older(version, installed):
        raise ValueError(
            f"{module.value}: refusing to install {version} over {installed} — "
            "downgrading a module's schema would lose data"
        )

    try:
        upgrade_module(descriptor)
    except Exception as exc:  # noqa: BLE001 — reported, then re-raised
        record_event(
            event_type="module.migration_failed",
            user_id=actor_id,
            payload={"module": module.value, "detail": str(exc)[:500]},
        )
        raise

    set_enabled(module, enabled=True, actor_id=actor_id, version=version)
    record_event(
        event_type="module.enabled",
        user_id=actor_id,
        payload={"module": module.value, "version": version},
    )


def deactivate(module: Module, *, actor_id: str) -> None:
    """Unmounts routers. Touches no schema, ever."""
    set_enabled(module, enabled=False, actor_id=actor_id)
    record_event(
        event_type="module.disabled",
        user_id=actor_id,
        payload={"module": module.value},
    )


def uninstall(module: Module, *, actor_id: str) -> None:
    """Removes code. Leaves the tables and the version row.

    So a reinstall resumes rather than restarts — and so the data a
    determination relied on is still there to explain it.
    """
    from modules.registry import installed_root
    import shutil

    deactivate(module, actor_id=actor_id)
    shutil.rmtree(installed_root() / module.value, ignore_errors=True)
    record_event(
        event_type="module.uninstalled",
        user_id=actor_id,
        payload={"module": module.value},
    )


def _is_older(candidate: str, installed: str) -> bool:
    def parts(v: str) -> tuple[int, ...]:
        return tuple(int(p) for p in v.split(".") if p.isdigit())

    return parts(candidate) < parts(installed)
```

Add `current_version(module) -> str | None` to `src/modules/entitlement.py`. Add `module`, `version`, `detail` to `REVIEWED_SAFE_KEYS` in `src/audit/redact.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/ tests/audit/ -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/modules/activation.py src/modules/entitlement.py src/audit/redact.py tests/modules/test_activation.py
git commit -m "Flip the switch last, so a failure means off and not broken"
```

---

### Task 6: The three structural rails

**Files:**
- Create: `tests/modules/test_structural_rails.py`

**Interfaces:**
- Consumes: everything above. Adds no production code — these are tests, not review conventions.

- [ ] **Step 1: Write the failing test**

```python
# tests/modules/test_structural_rails.py
"""Three rules that must not be review conventions.

Rail 2 is the one that would only ever fail in the field: a core migration
referencing a module table works perfectly on a developer's machine, where
every module is present, and fails on the customer who did not buy it.
"""

import ast
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
CORE_MIGRATIONS = ROOT / "alembic" / "versions"
MODULE_PREFIXES = ("consent_",)


def _module_migration_files():
    for pkg in (SRC / "modules").iterdir():
        migrations = pkg / "migrations"
        if migrations.is_dir():
            yield pkg.name, sorted(migrations.glob("*.py"))


def test_rail_1_module_tables_carry_their_module_prefix():
    """Two modules cannot collide, and a core migration touching a module
    table is visible by name."""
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
                    assert name.startswith(f"{module_id}_"), (
                        f"{path.name}: table {name!r} must start with "
                        f"{module_id!r} so it can never collide with another "
                        "module or be mistaken for a core table"
                    )


def test_rail_2_no_core_migration_references_a_module_table():
    """A module may reference `users`; core may never reference a module."""
    offenders = []
    for path in CORE_MIGRATIONS.glob("*.py"):
        text = path.read_text()
        for prefix in MODULE_PREFIXES:
            if prefix in text:
                offenders.append(f"{path.name} references {prefix}*")
    assert offenders == [], (
        "core migrations must never reference a module's tables — the module "
        f"may not be installed. Offenders: {offenders}"
    )


def test_rail_2b_no_core_model_declares_a_module_foreign_key():
    text = (SRC / "db" / "models.py").read_text()
    for prefix in MODULE_PREFIXES:
        assert f'ForeignKey("{prefix}' not in text


def test_rail_3_every_module_chain_has_its_own_version_table():
    from auth.roles import Module
    from modules.migrate import version_table_for

    seen = {version_table_for(m) for m in Module}
    assert len(seen) == len(list(Module)), "version tables must be distinct"
    assert "alembic_version" not in seen, (
        "a module must never write the core chain's version table"
    )


def test_no_module_migration_ships_its_own_alembic_env():
    """A pack ships version scripts and nothing else. An env.py inside a pack
    is a way to reach the core chain."""
    for _, files in _module_migration_files():
        assert not any(p.name == "env.py" for p in files)


def test_module_tables_are_never_dropped_outside_their_own_downgrade():
    """`deactivate` and `uninstall` must not drop tables."""
    text = (SRC / "modules" / "activation.py").read_text()
    assert "drop_table" not in text
    assert "DROP TABLE" not in text.upper()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_structural_rails.py -q`
Expected: FAIL — no `src/modules/consent/migrations/` exists yet, so `test_rail_1` collects nothing and `test_rail_3` may pass vacuously. **The failure to look for is `test_rail_1` finding no files.** Add the Consent shell (Task 7) and re-run; the rails then have something to check.

- [ ] **Step 3: Write minimal implementation**

No production code. If any rail fails, fix the offending migration or model — never the rail.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_structural_rails.py -q`
Expected: PASS after Task 7 lands. Run it again as the last step of Task 7.

- [ ] **Step 5: Commit**

```bash
git add tests/modules/test_structural_rails.py
git commit -m "Turn three module rules into tests instead of conventions"
```

---

### Task 7: The Consent shell

**Files:**
- Create: `src/modules/consent/__init__.py`, `src/modules/consent/api.py`, `src/modules/consent/migrations/c001_consent_shell.py`
- Test: `tests/modules/test_consent_shell.py`

**Interfaces:**
- Consumes: `ModuleDescriptor`, `NavEntry` (Task 3); `require_module_member` (identity plan Task 5).
- Produces: `CONSENT_DESCRIPTOR`; `GET /api/consent/status`.

**No Consent product decisions are taken here.** Drafting consents, auditing old consents for contactability, and non-compliance handling all wait for the documents that are coming. Anything this shell asserted about them would be a guess that later reads as a requirement.

- [ ] **Step 1: Write the failing test**

```python
# tests/modules/test_consent_shell.py
"""The shell exists to be the thing that gets installed.

A module system with exactly one always-present module exercises none of its
own machinery: nothing installs, nothing mounts, nothing is refused. These
tests are D's real coverage; the shell is the vehicle.
"""

from auth.roles import Module, ModuleRole
from modules.activation import activate, deactivate

IRB_ANALYST = {Module.IRB_REVIEW: ModuleRole.ANALYST}
CONSENT_ANALYST = {Module.CONSENT: ModuleRole.ANALYST}


def test_a_disabled_module_404s_rather_than_403s(client_factory, seeded_admin):
    """403 tells a caller the feature exists. An institution that did not buy
    Consent should not learn about it from an error code -- and the natural
    implementation of a permission check produces 403, so this needs a test to
    stay true."""
    c = client_factory(module_roles=CONSENT_ANALYST)
    assert c.get("/api/consent/status").status_code == 404


def test_an_enabled_module_serves_its_member(
    fake_installed_module, client_factory, seeded_admin
):
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    c = client_factory(module_roles=CONSENT_ANALYST)
    assert c.get("/api/consent/status").status_code == 200


def test_an_irb_analyst_is_denied_on_consent(
    fake_installed_module, client_factory, seeded_admin
):
    """The per-module role model, exercised by two real modules."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    c = client_factory(module_roles=IRB_ANALYST)
    assert c.get("/api/consent/status").status_code == 404


def test_disabling_unmounts_the_route_again(
    fake_installed_module, client_factory, seeded_admin
):
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    deactivate(Module.CONSENT, actor_id=seeded_admin)
    c = client_factory(module_roles=CONSENT_ANALYST)
    assert c.get("/api/consent/status").status_code == 404


def test_nav_lists_only_the_modules_the_caller_may_enter(
    fake_installed_module, client_factory, seeded_admin
):
    """Nav is data from the server. The frontend never learns which modules
    exist, which is what stops "hide the Consent tab" from being a
    client-side lie."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    c = client_factory(module_roles=IRB_ANALYST)
    listed = {m["id"] for m in c.get("/api/modules").json()}
    assert listed == {"irb_review"}


def test_the_shell_owns_exactly_one_table(fake_installed_module, seeded_admin, db_engine):
    import sqlalchemy as sa

    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    consent_tables = [
        t for t in sa.inspect(db_engine).get_table_names() if t.startswith("consent_")
    ]
    assert consent_tables == ["consent_documents"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_consent_shell.py -q`
Expected: FAIL — 404 on `/api/modules`, and no consent package

- [ ] **Step 3: Write minimal implementation**

```python
# src/modules/consent/migrations/c001_consent_shell.py
"""One table, so the module owns schema and the seam is genuinely exercised.

`consent_documents` is deliberately minimal. The Consent product's real schema
waits for the documents that are coming; guessing it here would produce a
migration that later has to be undone on installs that already ran it.

Revision ID: c001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "consent_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        # A module may reference a core table. Core may never reference back.
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("consent_documents")
```

```python
# src/modules/consent/api.py
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from auth.dependency import AuthUser, require_module_member
from auth.roles import Module

router = APIRouter(
    prefix="/api/consent",
    tags=["consent"],
    dependencies=[Depends(require_module_member(Module.CONSENT))],
)


@router.get("/status")
def status(
    current_user: Annotated[AuthUser, Depends(require_module_member(Module.CONSENT))],
) -> dict[str, str]:
    """The shell's only endpoint. It exists to be mounted and unmounted."""
    return {"module": "consent", "state": "shell"}
```

`src/modules/consent/__init__.py` exports `CONSENT_DESCRIPTOR` with `migrations_dir` pointing at the sibling `migrations/` directory.

In `src/app.py`, replace the fixed `include_router` calls for module-owned routers with a loop over `active()`, and add `GET /api/modules` returning the caller's visible modules.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/ -q`
Expected: PASS, including `test_structural_rails.py` which now has a real module chain to check.

- [ ] **Step 5: Commit**

```bash
git add src/modules/consent/ src/app.py tests/modules/test_consent_shell.py
git commit -m "Give the module system something that actually installs"
```

---

### Task 8: The admin surface

> **DONE (2026-09-05, commit `5ded8e2`). What this task said and what the tree
> needed, corrected — the tree wins:**
>
> 1. **The gate.** The plan says `require_super_admin` and
>    `require_install_admin`. Neither is right any more: `require_install_admin`
>    is gone (it meant "admin of ANY module" and carried three privilege
>    escalations), and the vendor axis is not a higher rung. Enabling a module
>    is **`require_system_admin()`** — an institution must not need the vendor
>    on the phone to switch on a product it bought.
> 2. Consequently `test_a_super_admin_can_enable_a_module` inverts: a vendor
>    super-admin gets **403**, and an admin of *every* module gets 403 too.
> 3. `test_using_super_admin_is_audited` does not apply. The event that matters
>    is `module.enabled`, from the activation layer.
> 4. **The GET is system-admin too**, not "so an institution admin can see what
>    they have". The list names every module in the release, so it answers "what
>    did this institution buy" — the fact `require_module_member`'s 404 exists to
>    keep from an admin of a different module.
> 5. `db.session.session_scope` does not exist; `with SessionLocal() as s:`.
> 6. **"call `set_enabled(Module.IRB_REVIEW, ...)` in the setup handler" is
>    wrong twice.** `set_enabled` writes no audit event by design, so the
>    commercial control would flip with nothing in the trail; and setup is one of
>    **three** paths that mint the first admin (`auth/local.py::
>    create_local_admin`, `auth/bootstrap.py::maybe_grant_bootstrap_admin` —
>    itself reached through two doors — and `api/auth.py::_claim_first_admin`).
>    All are wired, through `activation.ensure_first_run_entitlement`.
> 7. **The task's file list is incomplete and the omission is the dangerous
>    part.** `src/app.py` (the conditional mount loop) is not listed, and
>    entitlement without mounting is a switch nothing reads while first-run
>    entitlement without mounting is harmless — so shipping either alone is
>    wrong. They landed together. `src/api/modules.py` (the nav endpoint Task 9
>    consumes) was also unlisted.
> 8. **`POST /api/admin/modules/install` (multipart) is deferred**, not built.
>    It needs a `PackSpec` — id, URL, pinned SHA-256 from a release-managed
>    catalog — and no module pack format, catalog or checksum exists yet. An
>    upload endpoint without one is an unverified-archive install path into the
>    process's own code.
> 9. **`DELETE /api/admin/modules/{id}` refuses (409) for a bundled module.**
>    `uninstall` removes an installed pack's directory; a bundled module's code
>    ships in the release and is still there afterwards, so performing it would
>    report a removal that did not happen. Both modules are bundled today, so
>    today it always refuses.
> 10. The entitlement migration is **0032**, not 0029 (0029 is the system-admin
>     tier, 0030 audit scope, 0031 attribution snapshots).
> 11. `module.installed` is in this plan's event list and nothing emits it;
>     `audit/scope.py`'s structural test fails on a stale entry, so it was not
>     added. `module.{enabled,disabled,migration_failed,uninstalled}` were
>     already classified.
> 12. **`tests/conftest.py` had to seed the baseline entitlement.** A freshly
>     migrated database is an install nobody has run, so with conditional
>     mounting every existing route test asks it for a product it never switched
>     on. `tests/modules/` clears the seed again, or its own assertions would be
>     vacuous.
> 13. `tests/auth/test_router_scoping.py::_ROUTER_SCOPES` and
>     `tests/auth/test_route_count.py` (67 → 71, with design.md §16.4 and
>     CLAUDE.md) both had to be updated — neither is mentioned here.
> 14. A comment in `_claim_first_admin` claiming `module_entitlements` "does not
>     exist yet" was stale and is corrected.


**Files:**
- Create: `src/api/admin/modules.py`
- Modify: `src/api/admin/__init__.py`, `src/api/auth.py` (enable IRB Review at first-run setup)
- Test: `tests/modules/test_modules_api.py`

**Interfaces:**
- Consumes: `activate`, `deactivate`, `uninstall` (Task 5); `require_super_admin` (identity plan Task 5).
- Produces: `GET /api/admin/modules`, `POST /api/admin/modules/{id}/enable`, `POST /api/admin/modules/{id}/disable`, `POST /api/admin/modules/install` (multipart), `DELETE /api/admin/modules/{id}`.

- [x] **Step 1: Write the failing test**

```python
# tests/modules/test_modules_api.py
"""Enabling a module is the vendor tier's action -- that IS the commercial
control (spec decision 10)."""

import pytest

from auth.roles import Module, ModuleRole

INSTALL_ADMIN = {Module.IRB_REVIEW: ModuleRole.ADMIN}


def test_an_institution_admin_cannot_enable_a_module(client_factory, fake_installed_module):
    """They bought what they bought. Enabling is what the vendor does."""
    c = client_factory(module_roles=INSTALL_ADMIN)
    assert c.post("/api/admin/modules/consent/enable").status_code == 403


def test_a_super_admin_can_enable_a_module(client_factory, fake_installed_module):
    c = client_factory(module_roles=INSTALL_ADMIN, is_super_admin=True)
    assert c.post("/api/admin/modules/consent/enable").status_code == 200


def test_enabling_a_module_with_no_code_is_refused(client_factory):
    """Entitlement cannot mount what is not there -- the container operator
    who enabled Consent before deploying the image carrying it."""
    c = client_factory(module_roles=INSTALL_ADMIN, is_super_admin=True)
    resp = c.post("/api/admin/modules/consent/enable")
    assert resp.status_code == 422
    assert "no code is installed" in resp.json()["detail"]


def test_listing_shows_code_presence_and_entitlement_separately(
    client_factory, fake_installed_module
):
    """Two facts, shown as two facts. An operator debugging "why is Consent
    missing" needs to know which one is false."""
    c = client_factory(module_roles=INSTALL_ADMIN, is_super_admin=True)
    listed = {m["id"]: m for m in c.get("/api/admin/modules").json()}
    assert listed["consent"]["installed"] is True
    assert listed["consent"]["enabled"] is False


def test_using_super_admin_is_audited(client_factory, fake_installed_module):
    from db.models import AuditEvent
    from db.session import session_scope

    c = client_factory(module_roles=INSTALL_ADMIN, is_super_admin=True)
    c.post("/api/admin/modules/consent/enable")
    with session_scope() as s:
        kinds = [e.event_type for e in s.query(AuditEvent).all()]
    assert "auth.superadmin_used" in kinds


def test_first_run_setup_enables_irb_review(mock_idp_client):
    """A fresh install must not ship with nothing mounted.

    Absence of an entitlement row means off (Task 2), which is right for
    Consent and would be a dead app for IRB Review.
    """
    from modules.entitlement import is_enabled

    mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "boss@uni.test", "password": "pw", "display_name": "B"},
    )
    assert is_enabled(Module.IRB_REVIEW) is True
```

- [x] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/test_modules_api.py -q`
Expected: FAIL — 404 on `/api/admin/modules`

- [x] **Step 3: Write minimal implementation**

`src/api/admin/modules.py` — a router gated by `require_super_admin()`, except `GET /api/admin/modules` which is `require_install_admin()` so an institution admin can *see* what they have without being able to change it. Install accepts an uploaded archive and routes it through `mlpacks.store`'s now-safe install path (Task 1). Enable calls `activate` and maps `ValueError` to 422.

In `src/api/auth.py`'s setup handler, call `set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=<new admin id>)` after creating the first admin.

- [x] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/modules/ tests/auth/ -q`
Expected: PASS

- [x] **Step 5: Commit**

```bash
git add src/api/admin/modules.py src/api/admin/__init__.py src/api/auth.py tests/modules/test_modules_api.py
git commit -m "Let the vendor switch on what the institution bought"
```

---

### Task 9: Frontend — server-driven nav and a Modules tab

> **DONE (2026-09-05, commit `43c437d`). Corrections:**
>
> 1. **`LandingPage` was not the only nav source, and not the important one.**
>    `AppShell.useNav` is what builds the in-app nav; both now read
>    `useModules()`. `MODULE_ROUTES` and `navItemsForModules` are **deleted**
>    rather than left beside the new path — a client-side list of modules that
>    still exists is a client-side list of modules that gets used.
>    `MODULE_LABELS` stays: the Users panel grants roles per module, and a role
>    may be held in a module that is switched off.
> 2. **"The tab renders only when the session is elevated" → system admin.**
>    `systemAdmin: true` in `AdminPage.GROUPS`, matching the server's gate;
>    `AdminPage.test.tsx::SYSTEM_ONLY_TABS` had to gain the entry or its
>    every-tab-is-classified test fails.
> 3. The **install-from-file control is dropped** with the install endpoint
>    (Task 8 correction 8).
> 4. **The tab offers no Remove for a bundled module** and says why in the row,
>    rather than a button whose only outcome is the server's 409.
> 5. Added, beyond the plan: the tab reports that a change takes effect at the
>    next restart (`app.py` mounts once at construction), and the
>    "not installed" case is asserted in both directions — the plan's two tests
>    would both pass against a screen that derived `installed` from `enabled`.
> 6. `AppShell.test.tsx`'s `useNav` block asserted the retired route map and was
>    rewritten against the endpoint; its render cases needed the endpoint
>    stubbed.


**Files:**
- Create: `frontend/src/api/modules.ts`, `frontend/src/pages/admin/ModulesTab.tsx`
- Modify: `frontend/src/pages/AdminPage.tsx`, `frontend/src/pages/LandingPage.tsx`
- Test: `frontend/src/pages/admin/__tests__/ModulesTab.test.tsx`

**Interfaces:**
- Consumes: `GET /api/modules`, `GET /api/admin/modules`.
- Produces: `useModules()`, `useAdminModules()`.

- [x] **Step 1: Write the failing test**

```tsx
// frontend/src/pages/admin/__tests__/ModulesTab.test.tsx
import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ModulesTab } from "../ModulesTab";
import { renderWithProviders } from "@/test/utils";

const rows = [
  { id: "irb_review", display_name: "IRB Review", installed: true, enabled: true },
  { id: "consent", display_name: "Consent", installed: true, enabled: false },
];

describe("ModulesTab", () => {
  it("shows code presence and entitlement as two separate facts", async () => {
    // An operator debugging "why is Consent missing" needs to know which of
    // the two is false. One combined status would hide exactly that.
    vi.spyOn(global, "fetch").mockResolvedValue(
      new Response(JSON.stringify(rows)),
    );
    renderWithProviders(<ModulesTab />);
    await waitFor(() =>
      expect(screen.getByTestId("consent-installed")).toHaveTextContent(/installed/i),
    );
    expect(screen.getByTestId("consent-enabled")).toHaveTextContent(/off/i);
  });

  it("disables the enable action when no code is present", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify([
          { id: "consent", display_name: "Consent", installed: false, enabled: false },
        ]),
      ),
    );
    renderWithProviders(<ModulesTab />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /enable/i })).toBeDisabled(),
    );
  });
});
```

- [x] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx vitest run src/pages/admin/__tests__/ModulesTab.test.tsx`
Expected: FAIL — cannot resolve `../ModulesTab`

- [x] **Step 3: Write minimal implementation**

`ModulesTab` renders one row per module with separate **Installed** and **Enabled** cells, an Enable/Disable action disabled when `installed === false`, and an install-from-file control. The tab renders only when the session is elevated. `LandingPage` builds nav from `useModules()` rather than a hardcoded list.

- [x] **Step 4: Run test to verify it passes**

Run: `cd frontend && npx vitest run && npm run typecheck`
Expected: PASS, no type errors

- [x] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "Show whether a module is absent or merely switched off"
```

---

### Task 10: Full suite, the container path, and the docs

**Files:**
- Modify: `CLAUDE.md`, `design.md`, `Dockerfile` (module volume)

- [ ] **Step 1: Run the full suite**

Run: `PYTHONPATH=src .venv/bin/pytest -q`
Expected: PASS

- [ ] **Step 2: Verify both migration chains coexist on a populated database**

```bash
cp irb_explorer.db /tmp/twochain.db
DATABASE_URL=sqlite:////tmp/twochain.db PYTHONPATH=src .venv/bin/alembic upgrade head
DATABASE_URL=sqlite:////tmp/twochain.db PYTHONPATH=src .venv/bin/python -c "
import sqlalchemy as sa
from auth.roles import Module
from modules.consent import CONSENT_DESCRIPTOR
from modules.migrate import upgrade_module, module_version
eng = sa.create_engine('sqlite:////tmp/twochain.db')
with eng.connect() as c:
    core_before = c.execute(sa.text('select version_num from alembic_version')).scalar()
upgrade_module(CONSENT_DESCRIPTOR)
with eng.connect() as c:
    core_after = c.execute(sa.text('select version_num from alembic_version')).scalar()
assert core_before == core_after, 'the module chain moved the core chain'
assert module_version(Module.CONSENT) == 'c001'
print('two chains, one database, core untouched')
"
```

- [ ] **Step 3: Verify the container path**

Add a `VOLUME` for `<data dir>/modules` to the `Dockerfile` and confirm a bundled module in the image is discovered without any install:

```bash
docker run --rm -v "$PWD":/work -w /work python:3.12-slim \
  bash -c 'pip install -q -e ".[dev]" && PYTHONPATH=src pytest -q tests/modules/'
```

Expected: PASS. **This is the step that proves the container claim** — that a module arriving by image update needs no installer.

- [ ] **Step 4: Update the docs**

Add a "Modules" section to `CLAUDE.md` stating the two facts, the two delivery routes, the three rails, and that module tables are never dropped. Add a `design.md` revision entry and a modules section. Record the new audit event types in `CLAUDE.md`'s event-type list.

- [ ] **Step 5: Commit**

```bash
git add CLAUDE.md design.md Dockerfile
git commit -m "Describe the module system the code now has"
```

---

## Self-Review

**Spec coverage:**

| Spec section | Task |
|---|---|
| §7 two facts (presence + entitlement) | 2, 3 |
| §7 bundled vs installed routes | 3, 10 (step 3) |
| §7 descriptor, IRB Review does not move | 3 |
| §7 disabled ⇒ 404 not 403 | 7 |
| §7 activation order | 5 |
| §7 removal never drops tables | 5 |
| §7 older version refused | 5 |
| §7 module-owned migrations, shared env | 4 |
| §7 separate version tables, not a branch | 4, 6 |
| §7 three structural rails | 6 |
| §7 validate before replace | 1 |
| §7 frontend nav is data | 7, 9 |
| §8 Consent shell, and the five things it proves | 7, 8 |
| §1 decision 10 (super-admin enables) | 8 |

**Deviation from spec, flagged not hidden:** spec §7 says a disabled module's endpoints 404. Task 7 implements that, but `require_module_admin` (identity plan) returns **403** for an analyst who *is* in the module — 404 only when they are not in it at all. An analyst already knows their module exists, so hiding it from them buys nothing. **This distinction is not in the spec; add it.**

**Type consistency:** `ModuleDescriptor` (Task 3) is the argument to `upgrade_module` (Task 4) and the return of `discover()` (Task 3), used unchanged in Tasks 5, 7, 8. `set_enabled(module, *, enabled, actor_id, version=None)` (Task 2) is called with exactly that signature in Task 5 and Task 8. `activate(module, *, actor_id, version=None)` (Task 5) is called with that signature in Tasks 7 and 8. `Module` and `ModuleRole` come from `auth.roles` throughout — never redefined here.

**Known gap, deliberate:** Task 8's install endpoint routes module archives through `mlpacks.store`, which validates `import_check` layout suitable for a site-packages tree. A module pack's layout is a package directory, not a site-packages tree. **The first implementer of Task 8 must confirm `PackSpec.import_check` fits a module pack, and if it does not, add a module-specific `_verify_layout` rather than loosening the pack one** — loosening it would weaken the ML-pack validation that Task 1 exists to protect.
