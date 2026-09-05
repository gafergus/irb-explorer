"""Migration 0029's backfill: who becomes a system administrator on upgrade.

The suite applies every migration to an EMPTY database, so this branch never
runs there — `users` has no rows at migration time and the backfill is a
no-op. On a live install it is the whole difference between an upgrade and a
lockout: nobody holds the new tier until somebody is written into it, and
there is no in-product way to mint the first one afterwards
(`POST /api/auth/setup` 404s once any user exists; `BOOTSTRAP_ADMIN_EMAIL`
stays shut while a module admin exists).

It is also the difference between an upgrade and a privilege escalation. The
backfill reads `users.role`, the column that decided install-wide authority
BEFORE this branch existed — not `user_module_roles`, which migration 0028
populated one revision earlier by mapping every `role != 'user'` (the retired
`reviewer` included) to `irb_review:admin`. Deriving the install tier from
those rows would promote every former content reviewer to system
administrator on a single-module install, which is every install today.

So the decision is exercised directly, against a real connection with real
rows, rather than trusted to a migration nobody can run twice.
`tests/auth/test_upgrade_from_a_populated_install.py` runs the whole
0028 → 0032 sequence against a seeded database and asserts the same thing
end to end.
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


def _person(name: str, *, role: str = "user", **grants: ModuleRole) -> str:
    """A user with a pre-branch `users.role` and whatever module roles 0028
    would have written for them."""
    with SessionLocal() as session:
        row = User(subject_id=f"test:{name}", email=f"{name}@uni.test", role=role)
        session.add(row)
        session.flush()
        for module, module_role in grants.items():
            grant_module_role(row.id, Module(module), module_role, session=session)
        session.commit()
        return row.id


def _run() -> list[str]:
    with SessionLocal() as session:
        return _backfill_user_ids(session.connection())


def test_a_fresh_install_carries_nobody_across():
    """No users, nothing to preserve. First-run setup mints system admin #1
    instead, and a backfill that invented one here would be inventing an
    administrator out of an empty table."""
    assert _run() == []


def test_an_install_of_plain_users_carries_nobody_across():
    """`user` was never install-wide authority.

    Mutation: select `role != 'user'`, or select every row. The analyst is
    returned and wakes up running the install.
    """
    _person("ana", role="user", irb_review=ModuleRole.ANALYST)
    assert _run() == []


def test_a_retired_reviewer_does_not_become_a_system_administrator():
    """THE escalation this backfill exists to avoid, stated as one row.

    On `main`, `reviewer` granted knowledge-base and house-voice authority
    (`require_content_reviewer`) and explicitly NOT admin. Migration 0028 maps
    it to `irb_review:admin` so the person keeps working; that is a module
    decision and it stays one. Nothing about it says "administers the
    install", and settings, `oidc_issuer`, vendor access and the
    install-scoped audit trail all hang off this tier.

    Mutation: read `user_module_roles` instead of `users.role` (the original
    implementation), or widen the WHERE clause to `role != 'user'`. The
    reviewer is returned and the branch ships the escalation.
    """
    _person("rev", role="reviewer", irb_review=ModuleRole.ADMIN)
    assert _run() == []


def test_the_pre_branch_admin_is_carried_across():
    """The shape every institution actually runs today. Without this, the
    upgrade leaves the one person who could configure the install unable to.

    Mutation: return `[]` unconditionally. This fails, and so does every real
    upgrade.
    """
    admin = _person("solo", role="admin", irb_review=ModuleRole.ADMIN)
    _person("ana2", role="user", irb_review=ModuleRole.ANALYST)
    assert _run() == [admin]


def test_a_module_admin_who_was_never_a_system_admin_is_not_promoted():
    """The rows 0028 wrote are not evidence about the install.

    A Consent-only module admin whose `users.role` is `user` administers one
    product. On a single-module install every module admin trivially
    administers "every module present", which is why the derived rule this
    replaced could not tell this person from an institution's administrator.

    Mutation: select from `user_module_roles WHERE role = 'admin'`. Both rows
    come back.
    """
    admin = _person("real_admin", role="admin")
    _person("consent_only", role="user", consent=ModuleRole.ADMIN)
    assert _run() == [admin]


def test_an_install_with_no_pre_branch_admin_gets_no_system_administrator():
    """Honest rather than generous: an install that had no administrator had
    none to preserve, and `BOOTSTRAP_ADMIN_EMAIL` is the way in.

    Mutation: fall back to "every module admin" when the admin set is empty
    (the old second rule). The reviewer and the analyst-turned-admin are
    carried across on the strength of rows 0028 wrote.
    """
    _person("rev2", role="reviewer", irb_review=ModuleRole.ADMIN)
    _person("ana3", role="user", irb_review=ModuleRole.ANALYST)
    assert _run() == []


@pytest.mark.parametrize("holders", [1, 3])
def test_the_result_is_deterministic(holders):
    """Sorted, so two runs of the same migration on the same data write the
    same rows in the same order — a set iteration order would make a
    migration's output depend on hash seeding."""
    ids = [
        _person(f"admin{i}", role="admin", irb_review=ModuleRole.ADMIN)
        for i in range(holders)
    ]
    assert _run() == sorted(ids)
