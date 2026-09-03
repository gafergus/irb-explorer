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

from sqlalchemy import select
from sqlalchemy.orm import Session

from audit.log import record_event
from db.models import SuperAdminGrant, UserModuleRole
from db.session import SessionLocal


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
    """
    row = session.scalar(
        select(UserModuleRole)
        .where(UserModuleRole.user_id == user_id)
        .where(UserModuleRole.module == module.value)
    )
    if row is not None and row.role == role.value:
        return row
    previous = row.role if row is not None else None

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
    "grant_module_role",
    "roles_for",
    "active_grant",
    "is_super_admin",
]
