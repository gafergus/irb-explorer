"""Entitlement is a row, and nothing is checked at runtime but the row.

No licence keys and no phone-home: switching a module on is a system
administrator's action, and that IS the commercial control. The plan called it
a super-admin action; the vendor tier is a separate, time-limited axis that
exists for install setup and diagnostics, so the standing authority to turn a
product on belongs to the install's own administrator.

Nothing here writes an audit event. `module.enabled` / `module.disabled` are
written by `modules/activation.py`, which is the layer that also runs the
module's migrations -- putting them here would claim a module went live at the
moment a row flipped, which is only true once the schema behind it exists.
"""

from __future__ import annotations

import pytest

from auth.roles import Module
from modules.entitlement import (
    current_version,
    enabled_modules,
    is_enabled,
    set_enabled,
)


@pytest.fixture
def actor(seeded_users: dict[str, str]) -> str:
    return seeded_users["admin"]


def test_a_module_is_disabled_until_someone_enables_it() -> None:
    """Absence of a row means off. A product nobody bought must not default
    to on because a migration created a row with a default."""
    assert is_enabled(Module.CONSENT) is False
    assert is_enabled(Module.IRB_REVIEW) is False


def test_the_migration_seeds_no_rows_at_all() -> None:
    """The stronger form of the test above, against the table rather than the
    reader: a seed row with `enabled=False` would still make "enabled" mean
    "somebody has not turned it off yet" the moment a later migration or a
    default changed. Nothing is there."""
    from db.models import ModuleEntitlement
    from db.session import SessionLocal

    with SessionLocal() as session:
        assert session.query(ModuleEntitlement).count() == 0


def test_enabling_and_disabling_round_trips(actor: str) -> None:
    set_enabled(Module.CONSENT, enabled=True, actor_id=actor)
    assert is_enabled(Module.CONSENT) is True
    set_enabled(Module.CONSENT, enabled=False, actor_id=actor)
    assert is_enabled(Module.CONSENT) is False


def test_enabled_modules_lists_only_the_live_ones(actor: str) -> None:
    set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=actor)
    set_enabled(Module.CONSENT, enabled=True, actor_id=actor)
    set_enabled(Module.CONSENT, enabled=False, actor_id=actor)
    assert enabled_modules() == {Module.IRB_REVIEW}


def test_enabled_modules_skips_a_row_for_an_unknown_module(actor: str) -> None:
    """A database written by a newer install can name a module this release
    has never heard of -- `Module("wharton_biobank")` raises `ValueError`.
    That row is data to read past on the path that decides what to mount, not
    a reason for an older build to fail to boot. `set_enabled` cannot produce
    this row (it only accepts a real `Module`), so it is written directly.
    """
    from db.models import ModuleEntitlement
    from db.session import SessionLocal

    with SessionLocal() as session:
        session.add(ModuleEntitlement(module="wharton_biobank", enabled=True))
        session.commit()
    set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=actor)

    assert enabled_modules() == {Module.IRB_REVIEW}


def test_enabling_records_who_and_when(actor: str) -> None:
    from db.models import ModuleEntitlement
    from db.session import SessionLocal

    set_enabled(Module.CONSENT, enabled=True, actor_id=actor, version="0.1.0")
    with SessionLocal() as session:
        row = session.get(ModuleEntitlement, "consent")
    assert row is not None
    assert row.enabled_by == actor
    assert row.enabled_at is not None
    assert row.version == "0.1.0"


def test_the_actors_name_is_snapshotted_beside_their_id(actor: str) -> None:
    """Migration 0031's rule, which the plan predates: an actor id is a plain
    column with a `*_name` snapshot beside it, so the row still says who
    switched a module on after that account is deleted."""
    from db.models import ModuleEntitlement
    from db.session import SessionLocal

    set_enabled(Module.CONSENT, enabled=True, actor_id=actor)
    with SessionLocal() as session:
        row = session.get(ModuleEntitlement, "consent")
        assert row is not None
        assert row.enabled_by_name == "test-user@example.test"


def test_a_bundled_module_records_no_version(actor: str) -> None:
    """`version` is the installed pack's version; IRB Review never installs."""
    from db.models import ModuleEntitlement
    from db.session import SessionLocal

    set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=actor)
    with SessionLocal() as session:
        row = session.get(ModuleEntitlement, "irb_review")
    assert row is not None
    assert row.version is None
    assert current_version(Module.IRB_REVIEW) is None


def test_disabling_keeps_the_installed_version(actor: str) -> None:
    """Turning a module off is not an uninstall: the code and its tables are
    still there, so the version they are at is still the truth. Clearing it
    would make a re-enable look like a first install and re-run migrations
    that have already run."""
    set_enabled(Module.CONSENT, enabled=True, actor_id=actor, version="0.2.0")
    set_enabled(Module.CONSENT, enabled=False, actor_id=actor)
    assert current_version(Module.CONSENT) == "0.2.0"


def test_re_enabling_without_a_version_does_not_forget_one(actor: str) -> None:
    set_enabled(Module.CONSENT, enabled=True, actor_id=actor, version="0.2.0")
    set_enabled(Module.CONSENT, enabled=False, actor_id=actor)
    set_enabled(Module.CONSENT, enabled=True, actor_id=actor)
    assert current_version(Module.CONSENT) == "0.2.0"


def test_current_version_of_a_module_nobody_enabled_is_none() -> None:
    assert current_version(Module.CONSENT) is None
