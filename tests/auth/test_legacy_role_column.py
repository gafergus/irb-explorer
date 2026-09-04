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

What the structural test below actually holds, stated exactly: **every `.role`
attribute read anywhere in `src/` is one of a short list somebody traced by
hand**, and today exactly one of them touches `users.role` at all (the Users
list rendering it for display). "Nothing decides access from the column" is
therefore not inferred by the test — no test can tell an access decision from
any other expression — it is a human judgement, made once per listed read, and
the test is what forces the judgement to be made again whenever the list would
change. The version this replaced claimed the same thing while matching
nothing: it filtered on the literal string `"User.role"`, which appears nowhere
in `src/`, and could not see an instance read like `user.role` even in
principle.
"""

from __future__ import annotations

import ast
import pathlib

from auth.bootstrap import _an_admin_already_exists, maybe_grant_bootstrap_admin
from auth.roles import Module, ModuleRole, grant_module_role, revoke_module_role, roles_for
from db.models import User, UserRole
from db.session import SessionLocal

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"

#: Every `.role` attribute READ under `src/`, file by file and expression by
#: expression, each one traced by hand to what it is reading and why that is
#: not an access decision. The set IS the assertion — see the test below.
#:
#: The expressions are deliberately verbatim rather than a per-file allowance.
#: A file-level allowlist is what this test used to be, and it could not fail:
#: the `auth/bootstrap.py` read that had to be deleted lived in an allowed
#: file, so listing the file forgave exactly the line the whole test exists
#: to catch.
_ALLOWED_ROLE_READS: dict[str, dict[str, str]] = {
    "api/admin/users.py": {
        "body.role": "the ModuleRole in a PUT body — the request, not a user row",
        "r.role": (
            "THE legacy column, read on a `users` row to DISPLAY it in the "
            "Users list beside module_roles. The one read of users.role left "
            "in src/, and it decides nothing"
        ),
        "rr.role": "a UserModuleRole row's role, building the real access map",
    },
    "auth/bootstrap.py": {
        "UserModuleRole.role": (
            "the column that confers access, in `_an_admin_already_exists`. "
            "`User.role` was read here too until 2026-09-04"
        ),
    },
    "auth/roles.py": {
        "UserModuleRole.role": "the module-role column, in the grant/revoke queries",
        "r.role": "a UserModuleRole row, in `roles_for`",
        "row.role": "a UserModuleRole row, in grant/revoke",
    },
}


def _reads_of_role() -> dict[str, set[str]]:
    """Every `X.role` attribute read under `src/`, by file, rendered back to
    source.

    Deliberately syntactic and over-broad: it catches `row.role` on a
    `UserModuleRole` as readily as `user.role` on a `User`, because "which
    class is this attribute on" is not something a syntactic scan can decide.
    Over-breadth is the point — a human decides, once, per expression, and
    writes the answer into `_ALLOWED_ROLE_READS`.

    Reads only (`ctx=Load`). Writing the column is expected and documented on
    three paths; deciding from it is what must not happen, and a decision is a
    read. `getattr(user, "role")` would slip past this, which is noted rather
    than defended: nothing in `src/` reaches an ORM attribute that way, and a
    scan that tried to would be guessing at strings.
    """
    found: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:  # pragma: no cover - src must parse
            continue
        hits = {
            ast.unparse(node)
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and node.attr == "role"
            and isinstance(node.ctx, ast.Load)
        }
        if hits:
            found[str(path.relative_to(SRC))] = hits
    return found


def test_no_module_decides_access_from_the_legacy_column():
    """Every `.role` read in `src/` is one somebody traced.

    Not "every read outside four known files", which is what this asserted
    until 2026-09-04 and which was vacuous twice over: the matcher required
    the literal string `User.role`, so it could not see `user.role` or
    `row.role` at all and in fact matched NOTHING in `src/`; and the four-file
    allowlist forgave whole files, including the one file whose read had just
    been deleted.

    Both directions are asserted, the same way `test_router_scoping.py`
    asserts `_UNGATED_BY_DESIGN`: an unlisted read fails, and a listed read
    that no longer exists fails too — otherwise the allowlist is consulted
    rather than checked, and stale entries accumulate as silent permission.

    Mutations, each of which must fail this:
      - put `if user.role == UserRole.ADMIN: return True` back into
        `maybe_grant_bootstrap_admin` — `user.role` is a new expression in an
        already-listed file, which the old file-level allowlist forgave;
      - put `select(User.id).where(User.role == UserRole.ADMIN)` into ANY
        module, listed or not;
      - delete an entry from `_ALLOWED_ROLE_READS` while its read still exists.
    Verified 2026-09-04 by running all three.
    """
    actual = _reads_of_role()
    expected = {path: set(reads) for path, reads in _ALLOWED_ROLE_READS.items()}
    unlisted = {
        path: sorted(reads - expected.get(path, set()))
        for path, reads in actual.items()
        if reads - expected.get(path, set())
    }
    vanished = {
        path: sorted(reads - actual.get(path, set()))
        for path, reads in expected.items()
        if reads - actual.get(path, set())
    }
    assert not unlisted, (
        "New `.role` read(s) in src/. users.role no longer confers access and "
        "is not kept in sync with user_module_roles (see auth/bootstrap.py). "
        "Trace each one and add it to _ALLOWED_ROLE_READS with what it reads, "
        f"or stop reading it: {unlisted}"
    )
    assert not vanished, (
        "_ALLOWED_ROLE_READS lists `.role` read(s) that no longer exist. "
        "Delete them, so the allowlist keeps saying something: "
        f"{vanished}"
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
