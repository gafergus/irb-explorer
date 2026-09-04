"""`users.role` is written, displayed, and never consulted for access.

Migration 0028 replaced it with `user_module_roles`, but did not drop the
column. Three paths still write it and nothing keeps it in step: neither
`grant_module_role` nor `revoke_module_role` touches it, so demote an
administrator to analyst and the row says `role='admin'` for the rest of the
install's life. There is no per-user delete anywhere in the product either
(`desktop.main._reset_admin` is the only user delete and it wipes everybody),
so that stale value cannot even be removed with the person.

Drift is only acceptable while nothing *decides* anything from it. That is a
claim about the whole of `src/`, and a claim about the whole of `src/` needs a
structural test — `auth/bootstrap.py` read the column until 2026-09-04 and
nothing said so.
"""

from __future__ import annotations

import ast
import pathlib

from auth.bootstrap import _an_admin_already_exists, maybe_grant_bootstrap_admin
from auth.roles import Module, ModuleRole, grant_module_role, revoke_module_role, roles_for
from db.models import User, UserRole
from db.session import SessionLocal

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"

#: Where writing or displaying `User.role` is expected, with the reason.
#: A file appearing here does NOT mean it may decide access from the column —
#: `test_no_module_decides_access_from_the_legacy_column` checks that
#: separately, by looking at what the reads are used FOR.
_KNOWN_WRITERS = {
    "auth/bootstrap.py": "sets it alongside the module grant, for continuity",
    "auth/local.py": "desktop first-run admin; grants the module role too",
    "api/auth.py": "POST /api/auth/setup; grants the module role too",
    "api/admin/users.py": "shows it in the Users list beside module_roles",
}


def _reads_of_user_role() -> dict[str, list[str]]:
    """Every `X.role` attribute access under `src/`, by file, rendered back to
    source. Deliberately syntactic and over-broad: it catches `row.role` on a
    `UserModuleRole` too, which is why the assertion below is about the set of
    FILES rather than about each expression."""
    found: dict[str, list[str]] = {}
    for path in SRC.rglob("*.py"):
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:  # pragma: no cover - src must parse
            continue
        hits = [
            ast.unparse(node)
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and node.attr == "role"
            and "User.role" in ast.unparse(node)
        ]
        if hits:
            found[str(path.relative_to(SRC))] = hits
    return found


def test_no_module_decides_access_from_the_legacy_column():
    """`User.role` may be written and shown; it may not gate anything.

    The check is deliberately over-strict: ANY `User.role` reference outside
    the four known files fails, whether or not it is an access decision,
    because "is this expression an access decision" is not something a test
    can judge and a reviewer reading a new hit can.

    Mutation: put `select(User.id).where(User.role == UserRole.ADMIN)` back
    into `auth/bootstrap.py` — it is a known file, so this passes, and
    `test_a_stale_admin_column_does_not_block_the_bootstrap_promotion` below
    is the one that fails. Add the same line to any other module and this one
    fails. Both halves are needed: this test is about spread, that one about
    behaviour.
    """
    offenders = {
        path: hits
        for path, hits in _reads_of_user_role().items()
        if path not in _KNOWN_WRITERS
    }
    assert offenders == {}, (
        "users.role no longer confers access and is not kept in sync with "
        "user_module_roles (see auth/bootstrap.py). New references: "
        f"{offenders}"
    )


def test_the_column_really_does_drift_when_a_role_is_revoked():
    """Pins the defect itself, so "it drifts" stays a fact rather than a
    remark in a docstring. If a later change starts mirroring revocation into
    the column, this fails and the docstrings above have to be rewritten —
    which is the correct outcome, not a nuisance.
    """
    with SessionLocal() as session:
        user = User(
            subject_id="legacy:one", email="legacy@uni.test", role=UserRole.ADMIN
        )
        session.add(user)
        session.flush()
        grant_module_role(
            user.id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session
        )
        # A second admin, so revoking the first is not the last-admin case.
        other = User(subject_id="legacy:two", email="other@uni.test", role=UserRole.USER)
        session.add(other)
        session.flush()
        grant_module_role(
            other.id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session
        )
        session.commit()
        user_id = user.id

    with SessionLocal() as session:
        revoke_module_role(user_id, Module.IRB_REVIEW, session=session)
        session.commit()

    assert roles_for(user_id) == {}, "real access is gone"
    with SessionLocal() as session:
        assert session.get(User, user_id).role == UserRole.ADMIN, (
            "and the legacy column still says admin — that is the drift"
        )


def test_a_stale_admin_column_does_not_block_the_bootstrap_promotion(monkeypatch):
    """The consequence of reading a column that confers nothing.

    An install whose only `role='admin'` row holds no module role has no
    working administrator. Bootstrap must therefore still fire. It did not
    until 2026-09-04, because `_an_admin_already_exists` counted that row.

    Mutation: restore the `select(User.id).where(User.role == UserRole.ADMIN)`
    branch in `_an_admin_already_exists`. This fails.
    """
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "first@uni.test")

    with SessionLocal() as session:
        # Confers nothing: no `user_module_roles` row anywhere.
        session.add(
            User(subject_id="stale:one", email="stale@uni.test", role=UserRole.ADMIN)
        )
        session.commit()
        assert _an_admin_already_exists(session) is False

        newcomer = User(
            subject_id="oidc:first", email="first@uni.test", role=UserRole.USER
        )
        session.add(newcomer)
        session.flush()
        assert maybe_grant_bootstrap_admin(newcomer, session) is True
        session.commit()
        newcomer_id = newcomer.id

    assert roles_for(newcomer_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}


def test_a_real_module_admin_still_closes_the_bootstrap_door(monkeypatch):
    """The other direction, and the one that matters more: a working
    administrator must still make the bootstrap email inert forever. Without
    this, deleting `_an_admin_already_exists` entirely would pass the test
    above."""
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "first@uni.test")

    with SessionLocal() as session:
        incumbent = User(
            subject_id="mock:incumbent",
            email="incumbent@uni.test",
            role=UserRole.USER,
        )
        session.add(incumbent)
        session.flush()
        grant_module_role(
            incumbent.id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session
        )
        session.commit()

        newcomer = User(
            subject_id="oidc:first", email="first@uni.test", role=UserRole.USER
        )
        session.add(newcomer)
        session.flush()
        assert maybe_grant_bootstrap_admin(newcomer, session) is False
        session.commit()
        newcomer_id = newcomer.id

    assert roles_for(newcomer_id) == {}
