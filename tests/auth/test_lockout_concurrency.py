"""Two admins of one module revoking each other at the same moment must not
both succeed.

Before this fix, `_refuse_lockout` (then living in `src/api/admin/users.py`)
counted other admins with a plain `SELECT count(...)` and no lock behind it.
`record_event`'s chain-head lock is taken well after that count, inside the
write that follows, so it did nothing to close the window: two threads could
each read "one other admin, I'm fine" before either of them committed its
DELETE, and both would proceed — leaving the module with zero admins, which
is exactly the state the guard exists to make unreachable.

The fix moves the count behind `_lock_module_admin_rows` (src/auth/roles.py),
which mirrors `audit.chain.lock_head`: on SQLite, a no-op UPDATE is issued
FIRST so the transaction takes SQLite's single whole-database write lock
before the count runs, and a concurrent racer blocks on `busy_timeout`
(db/session.py runs WAL + busy_timeout) until this transaction commits and
its effect — the row this thread deleted, or didn't — is visible.

This test is only meaningful as a genuine race: two real threads, each with
its own `SessionLocal()`, both aimed at the same module, released together.
"""

from __future__ import annotations

import threading

from auth.roles import LastAdminError, Module, ModuleRole, grant_module_role, revoke_module_role, roles_for
from db.models import User
from db.session import SessionLocal


def _user(email: str) -> str:
    with SessionLocal() as s:
        row = User(subject_id=f"race:{email}", email=email, role="user")
        s.add(row)
        s.commit()
        return row.id


def test_concurrent_revokes_do_not_leave_a_module_with_zero_admins():
    a_id = _user("racer-a@uni.test")
    b_id = _user("racer-b@uni.test")
    with SessionLocal() as s:
        grant_module_role(a_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=s, source="admin")
        grant_module_role(b_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=s, source="admin")
        s.commit()

    results: dict[str, str] = {}
    barrier = threading.Barrier(2)

    def revoke(*, actor_id: str, target_id: str, key: str) -> None:
        barrier.wait()
        try:
            with SessionLocal() as s:
                revoke_module_role(
                    target_id,
                    Module.IRB_REVIEW,
                    session=s,
                    revoked_by=actor_id,
                    source="admin",
                )
                s.commit()
            results[key] = "revoked"
        except LastAdminError:
            results[key] = "refused"

    # A revokes B's admin role, B revokes A's admin role, at the same time.
    t1 = threading.Thread(target=revoke, kwargs={"actor_id": a_id, "target_id": b_id, "key": "a_revokes_b"})
    t2 = threading.Thread(target=revoke, kwargs={"actor_id": b_id, "target_id": a_id, "key": "b_revokes_a"})
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)

    assert set(results.values()) == {"revoked", "refused"}, (
        f"expected exactly one side to win and one to be refused, got {results}"
    )

    still_admin = [
        uid
        for uid in (a_id, b_id)
        if roles_for(uid).get(Module.IRB_REVIEW) is ModuleRole.ADMIN
    ]
    assert len(still_admin) == 1, (
        f"module ended with {len(still_admin)} admins, expected exactly 1 "
        f"(results={results})"
    )


def test_a_concurrent_demote_and_revoke_do_not_leave_zero_admins_either():
    """The same race, but one side is a PUT-shaped demotion (grant a
    non-admin role) rather than a DELETE — `grant_module_role`'s own demotion
    branch has to serialize against `revoke_module_role`'s, not only against
    another `grant_module_role` call, since both mutate the same admin count.
    """
    a_id = _user("racer-c@uni.test")
    b_id = _user("racer-d@uni.test")
    with SessionLocal() as s:
        grant_module_role(a_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=s, source="admin")
        grant_module_role(b_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=s, source="admin")
        s.commit()

    results: dict[str, str] = {}
    barrier = threading.Barrier(2)

    def demote(*, actor_id: str, target_id: str) -> None:
        barrier.wait()
        try:
            with SessionLocal() as s:
                grant_module_role(
                    target_id,
                    Module.IRB_REVIEW,
                    ModuleRole.ANALYST,
                    session=s,
                    granted_by=actor_id,
                    source="admin",
                )
                s.commit()
            results["demote"] = "applied"
        except LastAdminError:
            results["demote"] = "refused"

    def revoke(*, actor_id: str, target_id: str) -> None:
        barrier.wait()
        try:
            with SessionLocal() as s:
                revoke_module_role(
                    target_id, Module.IRB_REVIEW, session=s, revoked_by=actor_id, source="admin"
                )
                s.commit()
            results["revoke"] = "applied"
        except LastAdminError:
            results["revoke"] = "refused"

    t1 = threading.Thread(target=demote, kwargs={"actor_id": a_id, "target_id": b_id})
    t2 = threading.Thread(target=revoke, kwargs={"actor_id": b_id, "target_id": a_id})
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)

    assert set(results.values()) == {"applied", "refused"}, results
    still_admin = [
        uid
        for uid in (a_id, b_id)
        if roles_for(uid).get(Module.IRB_REVIEW) is ModuleRole.ADMIN
    ]
    assert len(still_admin) == 1, (
        f"module ended with {len(still_admin)} admins, expected exactly 1 "
        f"(results={results})"
    )
