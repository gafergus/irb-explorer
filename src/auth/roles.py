"""Who a person is *in a module*, and who is temporarily a vendor.

Role used to be a property of a person (`users.role`). At an institution that
buys two products it is not: an analyst on IRB Review has no business in
Consent unless someone granted it.
"""

from __future__ import annotations

from enum import StrEnum


class Module(StrEnum):
    """An identifier, not an entitlement.

    Whether a module is installed and switched on is `module_entitlements`'
    question. This enum only says which module a role is scoped to — a role
    may be granted for a module that is not currently enabled, and simply does
    nothing until it is.
    """

    IRB_REVIEW = "irb_review"
    CONSENT = "consent"


class ModuleRole(StrEnum):
    """Two values, on purpose.

    Super-admin is absent because it is not module-scoped: it is install-wide
    and expires. Modelling it here would make permanent vendor access
    representable, and a schema that cannot express "forever" is a stronger
    guarantee than a convention that discourages it.
    """

    ADMIN = "admin"
    ANALYST = "analyst"


from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from audit.log import record_event
from db.models import SuperAdminGrant, UserModuleRole
from db.session import SessionLocal


#: The 409's `detail` text, `.format(module=...)`-ready. Pulled out to a
#: named constant — rather than left inline in the `raise` below — because
#: it is no longer only an exception message: `src/api/admin/users.py`
#: relays it verbatim into the HTTP response body, and
#: `frontend/src/pages/admin/UsersPanel.tsx` shows it verbatim to the admin
#: who tripped the lockout guard. A wording change made only at the `raise`
#: site would drift from what `tests/auth/test_module_role_api.py` pins
#: without this being the one place both agree to change.
LAST_ADMIN_DETAIL = "{module} would be left with no administrator."


class LastAdminError(Exception):
    """Raised when a change would leave a module with no administrator.

    Enforced HERE — inside `grant_module_role` and `revoke_module_role` —
    rather than only at the API layer, because `grant_module_role` has a
    second caller a route-level guard cannot see at all:
    `api.auth._provision_from_identity` calls it on every federated login
    with whatever `map_groups` says the directory claims mean. A group
    reassignment in the institution's IdP is therefore a second way to
    demote someone, and if the invariant lived only in
    `api/admin/users.py` that second door would walk straight past it — an
    institution could lock itself out of its own install by editing a
    directory group, with nobody at a keyboard to refuse it.

    The safer default, both here and at every call site: refuse the change,
    leave the row as it was, and audit the refusal
    (`auth.module_role_lockout_refused`) so the refusal itself is visible.
    An interactive caller (the admin API) turns this into a 409; the `idp`
    login path catches it, logs a warning, and carries on with the rest of
    sign-in — a directory edit must not fail someone's login, only fail to
    demote them.
    """


def _lock_module_admin_rows(session: Session, module: Module) -> None:
    """Serialize concurrent admin-count decisions for one module.

    Mirrors `audit.chain.lock_head`, for the same reason: two callers can
    each run the "how many OTHER admins does this module have" count before
    either of them WRITEs, both see the same (stale) answer, and both
    proceed — which is exactly how two admins of one module revoking each
    other at the same moment can both succeed and leave zero. `SELECT
    count(...)` with no lock behind it does not close that window; taking
    the lock has to happen before the count is read, not after.

    SQLite has no row-level locking, so the fix is `lock_head`'s trick: issue
    a write FIRST so the transaction takes SQLite's single whole-database
    write lock before the count below runs. `db/session.py` runs WAL +
    `busy_timeout`, so a concurrent racer blocks on that write until this
    transaction commits (or rolls back) rather than reading a torn state.
    Postgres uses `SELECT ... FOR UPDATE` on the module's admin rows — the
    direct row-level equivalent, without serializing the whole database.
    """
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        session.execute(
            update(UserModuleRole)
            .where(UserModuleRole.module == module.value)
            .values(module=module.value)  # no-op write: takes the write lock
        )
    else:
        session.execute(
            select(UserModuleRole.id)
            .where(UserModuleRole.module == module.value)
            .where(UserModuleRole.role == ModuleRole.ADMIN.value)
            .with_for_update()
        )


def _other_admins(session: Session, *, module: Module, exclude_user_id: str) -> int:
    """How many admins `module` has, not counting `exclude_user_id`.

    Call only after `_lock_module_admin_rows` — this count is only as good
    as the lock taken ahead of it.
    """
    return session.scalar(
        select(func.count())
        .select_from(UserModuleRole)
        .where(UserModuleRole.module == module.value)
        .where(UserModuleRole.role == ModuleRole.ADMIN.value)
        .where(UserModuleRole.user_id != exclude_user_id)
    )


def _refuse_if_last_admin(
    session: Session,
    *,
    user_id: str,
    module: Module,
    current_role: str,
    attempted: str,
    actor_id: str | None,
    source: str,
) -> None:
    """Lock, count, and raise `LastAdminError` (having audited the refusal)
    if taking `current_role` away from `user_id` would leave `module` with
    no administrator. A no-op unless `current_role` is ADMIN."""
    if current_role != ModuleRole.ADMIN.value:
        return
    _lock_module_admin_rows(session, module)
    if _other_admins(session, module=module, exclude_user_id=user_id) > 0:
        return
    record_event(
        event_type="auth.module_role_lockout_refused",
        user_id=user_id,
        user_id_fk=actor_id,
        payload={
            "module": module.value,
            "role": current_role,
            "source": source,
            "attempted": attempted,
        },
        session=session,
    )
    raise LastAdminError(LAST_ADMIN_DETAIL.format(module=module.value))


def grant_module_role(
    user_id: str,
    module: Module,
    role: ModuleRole,
    *,
    session: Session,
    granted_by: str | None = None,
    source: str = "admin",
) -> UserModuleRole:
    """Give (or change) this person's role in one module.

    Takes the caller's session rather than opening its own: the callers are
    mid-transaction creating or signing in the user the grant is for, and a
    grant that committed while the user row rolled back would be a row
    pointing at nobody.

    Upserts rather than inserts because `uq_user_module` allows exactly one
    role per person per module — re-granting is how a role is *changed*, and
    that is the whole point of there being no precedence rule.

    Two things this function is careful about, both because a federated login
    now calls it on every sign-in with whatever the claims say:

    **It is silent when nothing changed.** Re-granting the role someone
    already holds writes no audit event and does not touch `granted_by` or
    `granted_at`. Otherwise every login would rewrite the row and bury the
    real change — who granted admin, and when — under a stream of identical
    events. A person's attribution survives their own logins.

    **It says so when something did change.** A new role records
    `auth.module_role_granted`; a changed one records
    `auth.module_role_changed` carrying the role it replaced. `source` is the
    provenance: "idp" means the claims decided it and no person did, which is
    why `granted_by` is null in that case rather than misleadingly blank.

    **Raises `LastAdminError`, changing nothing, if this would leave
    `module` with no administrator** — see the exception's docstring for why
    that has to be enforced here rather than only where a route can catch
    it. A caller re-granting the role someone already holds never reaches
    this check: the early return just below is unconditional, and a no-op
    cannot be a demotion.
    """
    row = session.scalar(
        select(UserModuleRole)
        .where(UserModuleRole.user_id == user_id)
        .where(UserModuleRole.module == module.value)
    )
    if row is not None and row.role == role.value:
        return row
    previous = row.role if row is not None else None

    if previous is not None and role != ModuleRole.ADMIN:
        _refuse_if_last_admin(
            session,
            user_id=user_id,
            module=module,
            current_role=previous,
            attempted="grant",
            actor_id=granted_by,
            source=source,
        )

    if row is None:
        row = UserModuleRole(user_id=user_id, module=module.value, role=role.value)
        session.add(row)
    else:
        row.role = role.value
    row.granted_by = granted_by
    row.granted_at = datetime.utcnow()
    session.flush()

    record_event(
        event_type=(
            "auth.module_role_granted"
            if previous is None
            else "auth.module_role_changed"
        ),
        user_id=user_id,
        payload={
            "module": module.value,
            "role": role.value,
            "previous_role": previous,
            "source": source,
        },
        session=session,
    )
    return row


def revoke_module_role(
    user_id: str,
    module: Module,
    *,
    session: Session,
    revoked_by: str | None = None,
    source: str = "admin",
) -> None:
    """Take a person's role in one module away, for real.

    The row IS the access, and this is the ONE place that deletes it — the
    same reason `grant_module_role` is the one place that writes it. Raises
    `LookupError` if `user_id` holds no role in `module` (nothing to
    revoke), or `LastAdminError`, changing nothing, if removing it would
    leave the module with no administrator — the same check
    `grant_module_role` runs on a demotion, via the same
    `_refuse_if_last_admin`, so a delete and a demote-by-grant cannot
    disagree about what "last admin" means.

    `revoked_by` rides two places on the successful event: `user_id_fk` (the
    real `users.id` FK `AuditFilter.user` already OR-matches against) and
    the payload's `revoked_by` key (classified PII in `audit/redact.py`,
    same class as `granted_to`/`target_user_id`). Both, because the row
    that used to be the only place a grant's actor survived
    (`UserModuleRole.granted_by`) is gone the instant this deletes it — an
    audit event that named only who LOST access, and not who took it away,
    left "who revoked this administrator" unanswerable from the database.
    """
    _lock_module_admin_rows(session, module)
    row = session.scalar(
        select(UserModuleRole)
        .where(UserModuleRole.user_id == user_id)
        .where(UserModuleRole.module == module.value)
    )
    if row is None:
        raise LookupError(f"No role in {module.value} to revoke")

    # Already inside the lock taken above; _refuse_if_last_admin's own lock
    # call is a harmless re-acquisition of the same SQLite write lock (or a
    # second, equally valid FOR UPDATE on Postgres), not a second decision.
    _refuse_if_last_admin(
        session,
        user_id=user_id,
        module=module,
        current_role=row.role,
        attempted="revoke",
        actor_id=revoked_by,
        source=source,
    )

    revoked_role = row.role
    session.delete(row)
    session.flush()
    record_event(
        event_type="auth.module_role_revoked",
        user_id=user_id,
        user_id_fk=revoked_by,
        payload={
            "module": module.value,
            "role": revoked_role,
            "source": source,
            "revoked_by": revoked_by,
        },
        session=session,
    )


def roles_for(user_id: str) -> dict[Module, ModuleRole]:
    """Every module role this person holds, keyed by module."""
    with SessionLocal() as s:
        rows = s.execute(
            select(UserModuleRole).where(UserModuleRole.user_id == user_id)
        ).scalars()
        return {Module(r.module): ModuleRole(r.role) for r in rows}


def active_grant(
    user_id: str, *, now: datetime | None = None
) -> SuperAdminGrant | None:
    """The live vendor grant for this person, or None.

    Deliberately queried per request rather than cached into the session:
    revocation must take effect on the next request, not at next login. A
    vendor whose access was pulled should lose it while they are still holding
    the page open.

    Returned detached (`s.expunge`) so the caller can read its columns after
    the session that loaded it has closed, without triggering a lazy-load
    against a dead connection.
    """
    moment = now or datetime.utcnow()
    with SessionLocal() as s:
        row = (
            s.execute(
                select(SuperAdminGrant)
                .where(SuperAdminGrant.user_id == user_id)
                .where(SuperAdminGrant.revoked_at.is_(None))
                .where(SuperAdminGrant.expires_at > moment)
                .order_by(SuperAdminGrant.expires_at.desc())
            )
            .scalars()
            .first()
        )
        if row is not None:
            s.expunge(row)
        return row


def is_super_admin(user_id: str, *, now: datetime | None = None) -> bool:
    return active_grant(user_id, now=now) is not None


__all__ = [
    "Module",
    "ModuleRole",
    "LastAdminError",
    "LAST_ADMIN_DETAIL",
    "grant_module_role",
    "revoke_module_role",
    "roles_for",
    "active_grant",
    "is_super_admin",
]
