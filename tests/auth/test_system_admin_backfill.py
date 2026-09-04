"""Migration 0029's backfill: who becomes a system administrator on upgrade.

The suite applies every migration to an EMPTY database, so this branch never
runs there — `user_module_roles` has no rows at migration time and the
backfill is a no-op. On a live install it is the whole difference between an
upgrade and a lockout: nobody holds the new tier until somebody is written
into it, and there is no in-product way to mint the first one afterwards
(`POST /api/auth/setup` 404s once any user exists; `BOOTSTRAP_ADMIN_EMAIL`
stays shut while a module admin exists).

So the decision is exercised directly, against a real connection with real
rows, rather than trusted to a migration nobody can run twice.
"""

from __future__ import annotations

import importlib.util
import pathlib

import pytest

from auth.roles import Module, ModuleRole, grant_module_role
from db.models import User
from db.session import SessionLocal

MIGRATION = (
    pathlib.Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "0029_system_admin.py"
)


def _backfill_user_ids(connection):
    """The migration's own function, loaded by path.

    `alembic/versions/` is not a package on `sys.path`, and copying the logic
    here would test the copy. Importing the file means a change to the
    migration is a change to what this asserts.
    """
    spec = importlib.util.spec_from_file_location("_m0029", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._backfill_user_ids(connection)


def _person(name: str, **grants: ModuleRole) -> str:
    with SessionLocal() as session:
        row = User(subject_id=f"test:{name}", email=f"{name}@uni.test", role="user")
        session.add(row)
        session.flush()
        for module, role in grants.items():
            grant_module_role(row.id, Module(module), role, session=session)
        session.commit()
        return row.id


def _run() -> list[str]:
    with SessionLocal() as session:
        return _backfill_user_ids(session.connection())


def test_a_fresh_install_carries_nobody_across():
    """No grants, nothing to preserve. First-run setup mints system admin #1
    instead, and a backfill that invented one here would be inventing an
    administrator out of an empty table."""
    assert _run() == []


def test_a_module_with_only_analysts_carries_nobody_across():
    """"Everyone who was an install admin" means admins. An install whose only
    grants are analyst seats had no install admin to preserve.

    Mutation: treat any grant as qualifying. This returns the analyst.
    """
    _person("ana", irb_review=ModuleRole.ANALYST)
    assert _run() == []


def test_the_single_module_install_carries_its_admin_across():
    """The shape every institution actually runs today. Without this, the
    upgrade leaves the one person who could configure the install unable to.

    Mutation: return `[]` unconditionally. This fails, and so does every real
    upgrade.
    """
    admin = _person("solo", irb_review=ModuleRole.ADMIN)
    _person("ana2", irb_review=ModuleRole.ANALYST)
    assert _run() == [admin]


def test_only_an_admin_of_every_module_carries_across_when_there_is_one():
    """The primary rule: the set that satisfied `_authorize_identity_change`,
    the stand-in this tier replaced. A Consent-only admin on a two-module
    install did NOT satisfy it and must not be promoted past it by an upgrade
    — the escalation would then survive the fix that closed it.

    Mutation: return every module admin unconditionally (drop the `complete`
    branch). The Consent-only admin is carried across and wakes up running
    the install.
    """
    both = _person("both", irb_review=ModuleRole.ADMIN, consent=ModuleRole.ADMIN)
    _person("consent_only", consent=ModuleRole.ADMIN)
    assert _run() == [both]


def test_a_module_staffed_only_by_analysts_still_counts_as_present():
    """`modules` is every module with any grant, not every administered one.

    An IRB Review admin on an install whose Consent module has only analysts
    is not an admin of every module, so they are not the "complete" set — and
    the fallback carries them anyway. Asserted because the alternative
    reading (count only administered modules) would quietly make them
    complete, which is the same conflation the old `installed_modules()`
    gate was careful to avoid.
    """
    irb = _person("irb", irb_review=ModuleRole.ADMIN)
    _person("cons_ana", consent=ModuleRole.ANALYST)
    assert _run() == [irb]


def test_disjoint_admins_are_all_carried_rather_than_none():
    """The fallback, and the reason it exists.

    Two modules, two admins, neither administering both: the primary rule
    selects nobody, and an install with no system administrator has no way
    back. Carrying both preserves exactly the authority each already had —
    `require_install_admin` said yes to both the moment before — and an
    administrator can narrow it afterwards.

    Mutation: delete the `else` and return only `complete`. This returns
    nothing, which is a locked-out institution.
    """
    a = _person("irb_boss", irb_review=ModuleRole.ADMIN)
    b = _person("consent_boss", consent=ModuleRole.ADMIN)
    assert _run() == sorted([a, b])


@pytest.mark.parametrize("holders", [1, 3])
def test_the_result_is_deterministic(holders):
    """Sorted, so two runs of the same migration on the same data write the
    same rows in the same order — a set iteration order would make a
    migration's output depend on hash seeding."""
    ids = [
        _person(f"admin{i}", irb_review=ModuleRole.ADMIN) for i in range(holders)
    ]
    assert _run() == sorted(ids)
