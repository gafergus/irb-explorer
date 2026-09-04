"""Granting, revoking and never losing the last system administrator.

The tier is a row (`system_admins`), so every claim here is about rows: that
one appears, that it is the only thing conferring the tier, that removing the
last one is refused, and that both the change and the refusal reach the audit
trail. `tests/auth/test_system_admin_scope.py` covers what the tier *reaches*;
this covers what it *is*.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from auth.roles import (
    LastSystemAdminError,
    Module,
    ModuleRole,
    grant_module_role,
    grant_system_admin,
    is_system_admin,
    revoke_system_admin,
    system_admin_ids,
)
from db.models import AuditEvent, SystemAdmin, User
from db.session import SessionLocal


def _user(email: str) -> str:
    with SessionLocal() as session:
        row = User(subject_id=f"test:{email}", email=email, role="user")
        session.add(row)
        session.commit()
        return row.id


def _events(event_type: str) -> list[AuditEvent]:
    with SessionLocal() as session:
        return list(
            session.scalars(
                select(AuditEvent).where(AuditEvent.event_type == event_type)
            ).all()
        )


# --- the tier is granted, never derived --------------------------------------


def test_admin_of_every_module_does_not_make_a_system_admin():
    """The product owner's sentence, at the storage layer.

    `is_system_admin` reads one table and only that table. Mutation: define
    it as "holds ADMIN in any module" (the old `is_install_admin`) or as
    "holds ADMIN in every module" — either answers True here.
    """
    user_id = _user("both@uni.test")
    with SessionLocal() as session:
        for module in (Module.IRB_REVIEW, Module.CONSENT):
            grant_module_role(user_id, module, ModuleRole.ADMIN, session=session)
        session.commit()

    assert is_system_admin(user_id) is False
    assert system_admin_ids() == set()

    # And the tier, once actually granted, is visible — so "always False"
    # would not pass this.
    with SessionLocal() as session:
        grant_system_admin(user_id, session=session, source="admin")
        session.commit()
    assert is_system_admin(user_id) is True


def test_the_row_is_the_tier_and_revoking_deletes_it():
    """No `revoked_at` column to drift from the privilege: revocation removes
    the row. Mutation: flag instead of delete — `system_admin_ids` then still
    contains the revoked person unless every reader learns about the flag.
    """
    keeper = _user("keeper@uni.test")
    leaver = _user("leaver@uni.test")
    with SessionLocal() as session:
        grant_system_admin(keeper, session=session)
        grant_system_admin(leaver, session=session)
        session.commit()
    assert system_admin_ids() == {keeper, leaver}

    with SessionLocal() as session:
        revoke_system_admin(leaver, session=session, revoked_by=keeper)
        session.commit()

    assert system_admin_ids() == {keeper}
    with SessionLocal() as session:
        assert (
            session.scalar(
                select(SystemAdmin).where(SystemAdmin.user_id == leaver)
            )
            is None
        )


def test_re_granting_is_silent_and_keeps_the_original_attribution():
    """A re-grant must not rewrite who decided this person runs the install.

    Mutation: drop the early return from `grant_system_admin` and always
    insert/update. `granted_by` becomes the second granter and a second
    `auth.system_admin_granted` event appears.
    """
    first = _user("first@uni.test")
    second = _user("second@uni.test")
    target = _user("target@uni.test")
    with SessionLocal() as session:
        grant_system_admin(target, session=session, granted_by=first)
        session.commit()
    with SessionLocal() as session:
        grant_system_admin(target, session=session, granted_by=second)
        session.commit()

    with SessionLocal() as session:
        row = session.scalar(
            select(SystemAdmin).where(SystemAdmin.user_id == target)
        )
    assert row.granted_by == first
    assert len(_events("auth.system_admin_granted")) == 1


# --- the last one cannot go --------------------------------------------------


def test_the_last_system_admin_cannot_be_removed():
    """An install with no system administrator has no in-product way back.

    Mutation: delete the `_refuse_if_last_system_admin` call from
    `revoke_system_admin`. The revoke succeeds and `system_admin_ids()` is
    empty — a locked-out institution.
    """
    only = _user("only@uni.test")
    with SessionLocal() as session:
        grant_system_admin(only, session=session)
        session.commit()

    with SessionLocal() as session:
        with pytest.raises(LastSystemAdminError):
            revoke_system_admin(only, session=session, revoked_by=only)
        session.commit()

    assert system_admin_ids() == {only}, "a refused revoke must change nothing"


def test_the_second_to_last_system_admin_can_be_removed():
    """The other direction. Without it, refusing every revoke would pass the
    test above and the tier could never be taken away from anyone."""
    a = _user("a@uni.test")
    b = _user("b@uni.test")
    with SessionLocal() as session:
        grant_system_admin(a, session=session)
        grant_system_admin(b, session=session)
        session.commit()

    with SessionLocal() as session:
        revoke_system_admin(b, session=session, revoked_by=a)
        session.commit()
    assert system_admin_ids() == {a}


def test_holding_module_admin_does_not_soften_the_last_admin_guard():
    """The guard counts `system_admins` rows, not administrators generally.

    An install with three module admins and one system admin still loses its
    only configurable-by-anyone state if that row goes. Mutation: count
    `user_module_roles` admins in `_other_system_admins`. This revoke
    succeeds.
    """
    only = _user("solo@uni.test")
    others = [_user("m1@uni.test"), _user("m2@uni.test")]
    with SessionLocal() as session:
        grant_system_admin(only, session=session)
        for other in others:
            grant_module_role(
                other, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session
            )
        session.commit()

    with SessionLocal() as session:
        with pytest.raises(LastSystemAdminError):
            revoke_system_admin(only, session=session, revoked_by=only)
        session.commit()
    assert system_admin_ids() == {only}


def test_revoking_someone_who_never_held_the_tier_is_a_lookup_error():
    """`LookupError`, not a silent no-op: an operator who typed the wrong id
    must not be told the revoke worked."""
    holder = _user("holder@uni.test")
    bystander = _user("bystander@uni.test")
    with SessionLocal() as session:
        grant_system_admin(holder, session=session)
        session.commit()
    with SessionLocal() as session:
        with pytest.raises(LookupError):
            revoke_system_admin(bystander, session=session, revoked_by=holder)


# --- the audit trail ---------------------------------------------------------


def test_granting_and_revoking_are_both_audited_with_who_did_it():
    """`auth.system_admin_granted` / `_revoked`, mirroring the module-role
    events. The actor rides `user_id_fk` (a real FK) AND the payload, because
    revocation deletes the row that was the only other record of it.

    Mutation: drop `user_id_fk=` from either `record_event` call, or drop the
    payload's `granted_by`/`revoked_by`. One assertion below fails, and "who
    made this person a system administrator" stops being answerable.
    """
    granter = _user("granter@uni.test")
    spare = _user("spare@uni.test")
    target = _user("target2@uni.test")
    with SessionLocal() as session:
        grant_system_admin(granter, session=session)
        grant_system_admin(spare, session=session)
        grant_system_admin(target, session=session, granted_by=granter)
        session.commit()
    with SessionLocal() as session:
        revoke_system_admin(target, session=session, revoked_by=granter)
        session.commit()

    granted = [e for e in _events("auth.system_admin_granted") if e.user_id == target]
    assert len(granted) == 1
    assert granted[0].user_id_fk == granter
    assert granted[0].payload["granted_by"] == granter
    assert granted[0].payload["source"] == "admin"

    revoked = _events("auth.system_admin_revoked")
    assert len(revoked) == 1
    assert revoked[0].user_id == target
    assert revoked[0].user_id_fk == granter
    assert revoked[0].payload["revoked_by"] == granter


def test_a_refused_last_admin_removal_is_itself_audited():
    """The attempt is what a security reviewer came to read.

    Mutation: move the `record_event` in `_refuse_if_last_system_admin` after
    the `raise`, or delete it. No row, and an install where somebody tried to
    remove its last administrator looks exactly like one where nobody did.
    """
    only = _user("last@uni.test")
    with SessionLocal() as session:
        grant_system_admin(only, session=session)
        session.commit()
    with SessionLocal() as session:
        with pytest.raises(LastSystemAdminError):
            revoke_system_admin(only, session=session, revoked_by=only)
        session.commit()

    rows = _events("auth.system_admin_lockout_refused")
    assert len(rows) == 1
    assert rows[0].user_id == only
    assert rows[0].payload["attempted"] == "revoke"


def test_the_payload_keys_survive_redaction_policy():
    """`granted_by` and `revoked_by` are raw `users.id` values, which
    `GET /api/admin/users` returns verbatim — so a redacted export that kept
    them would name the install's administrators.

    Mutation: move either key into `REVIEWED_SAFE_KEYS`. The structural scan
    in `tests/audit/test_redact.py` would still pass (a key in either set is
    classified); this is the one that says which set.
    """
    from audit.redact import PII_KEYS, REVIEWED_SAFE_KEYS

    assert {"granted_by", "revoked_by"} <= PII_KEYS
    assert not ({"granted_by", "revoked_by"} & REVIEWED_SAFE_KEYS)


# --- the HTTP surface --------------------------------------------------------


@pytest.fixture
def system_admin_client(client_factory, seeded_users):
    """A system admin with a REAL `system_admins` row behind them.

    `client_factory` overrides `get_current_user`, so the flag alone gets a
    caller past the gate — but the last-admin guard counts rows, and a test
    that only set the flag would be testing a guard with an empty table.
    """
    with SessionLocal() as session:
        grant_system_admin(seeded_users["admin"], session=session, source="setup")
        session.commit()
    return client_factory(
        module_roles={}, is_system_admin=True, user_id=seeded_users["admin"]
    )


def test_the_api_grants_and_lists(system_admin_client, seeded_users):
    resp = system_admin_client.put(
        f"/api/admin/system-admins/{seeded_users['vendor']}"
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user_id"] == seeded_users["vendor"]
    assert resp.json()["granted_by"] == seeded_users["admin"]

    listed = system_admin_client.get("/api/admin/system-admins").json()
    assert {row["user_id"] for row in listed} == {
        seeded_users["admin"],
        seeded_users["vendor"],
    }


def test_the_api_refuses_a_grant_to_a_user_who_does_not_exist(
    system_admin_client, seeded_users
):
    """404, and no row: `grant_system_admin` would happily write a
    `system_admins` row pointing at nothing if the route did not look first.

    Mutation: delete the `session.get(User, user_id)` check. On SQLite with
    `PRAGMA foreign_keys=ON` this surfaces as a 500 rather than a 404, which
    is a worse answer to a typo.
    """
    resp = system_admin_client.put("/api/admin/system-admins/nobody")
    assert resp.status_code == 404
    assert system_admin_ids() == {seeded_users["admin"]}, (
        "a refused grant must leave no row behind"
    )


def test_the_api_refuses_to_remove_the_last_one_with_a_409(
    system_admin_client, seeded_users
):
    """409 rather than 403: the caller has every right to make this change and
    would, in a moment where somebody else held the tier. What is wrong is the
    resulting state.

    The caller is removing THEMSELVES, which is the case this is really for.

    Mutation: map `LastSystemAdminError` to 403, or let it escape as a 500.
    """
    resp = system_admin_client.delete(
        f"/api/admin/system-admins/{seeded_users['admin']}"
    )
    assert resp.status_code == 409
    assert "system administrator" in resp.json()["detail"]
    assert system_admin_ids() == {seeded_users["admin"]}

    # And the refusal was recorded even though the transaction refused —
    # `delete_system_admin` commits the queued event on purpose.
    assert len(_events("auth.system_admin_lockout_refused")) == 1


def test_the_api_lets_the_last_one_go_once_there_are_two(
    system_admin_client, seeded_users
):
    """The other direction: hand over, then step down. Without this, refusing
    every DELETE would pass the test above."""
    assert (
        system_admin_client.put(
            f"/api/admin/system-admins/{seeded_users['vendor']}"
        ).status_code
        == 200
    )
    resp = system_admin_client.delete(
        f"/api/admin/system-admins/{seeded_users['admin']}"
    )
    assert resp.status_code == 204
    assert system_admin_ids() == {seeded_users["vendor"]}


def test_a_module_admin_cannot_grant_themselves_the_tier(
    client_factory, seeded_users
):
    """The escalation the whole tier exists to close, stated as an endpoint.

    An admin of BOTH modules is refused by the router before the route runs.
    Mutation: mount `system_admins_router` on `any_admin_router`. This answers
    200 and module admin becomes a self-service path to running the install.
    """
    caller = client_factory(
        module_roles={
            Module.IRB_REVIEW: ModuleRole.ADMIN,
            Module.CONSENT: ModuleRole.ADMIN,
        },
        user_id=seeded_users["admin"],
    )
    resp = caller.put(f"/api/admin/system-admins/{seeded_users['admin']}")
    assert resp.status_code == 403
    assert system_admin_ids() == set()
