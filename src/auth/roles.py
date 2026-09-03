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

from db.models import SuperAdminGrant, UserModuleRole
from db.session import SessionLocal


def grant_module_role(
    user_id: str,
    module: Module,
    role: ModuleRole,
    *,
    session: Session,
    granted_by: str | None = None,
) -> UserModuleRole:
    """Give (or change) this person's role in one module.

    Takes the caller's session rather than opening its own: the two callers
    are both mid-transaction creating the user the grant is for, and a grant
    that committed while the user row rolled back would be a row pointing at
    nobody.

    Upserts rather than inserts because `uq_user_module` allows exactly one
    role per person per module — re-granting is how a role is *changed*, and
    that is the whole point of there being no precedence rule.
    """
    row = session.scalar(
        select(UserModuleRole)
        .where(UserModuleRole.user_id == user_id)
        .where(UserModuleRole.module == module.value)
    )
    if row is None:
        row = UserModuleRole(user_id=user_id, module=module.value, role=role.value)
        session.add(row)
    else:
        row.role = role.value
    row.granted_by = granted_by
    row.granted_at = datetime.utcnow()
    session.flush()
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
