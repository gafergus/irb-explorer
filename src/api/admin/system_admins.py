"""Who administers the whole install.

**Only a system administrator may change this list.** Not a module admin,
however many modules they administer — that is the property the tier exists
for, and a self-service route from module admin to system admin would be the
same escalation `is_install_admin` was, wearing an endpoint. The gate is
declared once on the router, like every other file here.

**The list is not readable below the tier either.** A module admin sees, on
the Users screen, the module roles they may act on; who runs the install is
not one of them, and publishing it hands an attacker the list of accounts
worth phishing. There is no 404-vs-403 subtlety to make here — a module admin
already knows this install has administrators — so the refusal is an honest
403.

**Revocation is a delete, and the last one is refused.** `system_admins` has
no `revoked_at` (see `db.models.SystemAdmin`), and `auth.roles.
revoke_system_admin` will not remove the last row, including for a caller
removing themselves. An install whose last system admin resigns has no
in-product way back: the recovery paths are the vendor tier and direct
database access, both outside this file on purpose.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from auth.dependency import AuthUser, get_current_user, require_system_admin
from auth.roles import (
    LastSystemAdminError,
    grant_system_admin,
    revoke_system_admin,
)
from db.models import SystemAdmin, User
from db.session import SessionLocal

router = APIRouter(
    prefix="/system-admins",
    dependencies=[Depends(require_system_admin())],
)


class SystemAdminOut(BaseModel):
    """One system administrator, as the Users screen shows them.

    `email` and `display_name` come along because the caller is already
    entitled to the Users list and would otherwise have to join this against
    it client-side to render a name. `subject_id` deliberately does NOT — it
    is the key to somebody's federated identity, and `GET /api/admin/users`
    stopped publishing it on 2026-09-04 for exactly that reason (an IdP swap
    needs a `sub` to aim at). Handing it back here, on the endpoint that
    lists the highest-value accounts in the install, would undo that fix in
    the worst possible place.
    """

    user_id: str
    email: str
    display_name: str | None
    granted_by: str | None
    #: The granter's name as it was when they made the grant (the attribution
    #: snapshot). Not joined from `users`: the person who granted this may
    #: have left, and "granted by <uuid>" is not an answer.
    granted_by_name: str | None
    granted_at: datetime


@router.get("", response_model=list[SystemAdminOut])
def list_system_admins() -> list[SystemAdminOut]:
    """Everyone holding the install-wide tier, oldest grant first.

    Ordered by `granted_at` so the founding administrator — the one first-run
    setup created, whose `granted_by` is null — reads first rather than
    wherever the row happens to land.
    """
    with SessionLocal() as session:
        rows = session.execute(
            select(SystemAdmin, User)
            .join(User, User.id == SystemAdmin.user_id)
            .order_by(SystemAdmin.granted_at)
        ).all()
        return [
            SystemAdminOut(
                user_id=grant.user_id,
                email=user.email,
                display_name=user.display_name,
                granted_by=grant.granted_by,
                granted_by_name=grant.granted_by_name,
                granted_at=grant.granted_at,
            )
            for grant, user in rows
        ]


@router.put("/{user_id}", response_model=SystemAdminOut)
def put_system_admin(
    user_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> SystemAdminOut:
    """Make this person a system administrator.

    Idempotent, and silent about it: `grant_system_admin` returns the
    existing row unchanged and writes no second audit event, so re-asserting
    a grant does not rewrite who made it or when. 404 for a user id that does
    not exist — the same answer `put_module_role` gives, and for the same
    reason: there is nothing to grant to.
    """
    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No such user"
            )
        row = grant_system_admin(
            user_id, session=session, granted_by=current_user.id, source="admin"
        )
        out = SystemAdminOut(
            user_id=row.user_id,
            email=user.email,
            display_name=user.display_name,
            granted_by=row.granted_by,
            granted_by_name=row.granted_by_name,
            granted_at=row.granted_at,
        )
        session.commit()
    return out


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_system_admin(
    user_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> None:
    """Take the install-wide tier away. Module roles are untouched.

    409, not 403, when this would remove the last system administrator: the
    caller has every right to make this change and would in a moment where
    somebody else held the tier too. What is wrong is the resulting state,
    not the request — the same distinction `put_module_role` draws for
    `LastAdminError`, and the same commit-anyway handling, because
    `revoke_system_admin` has already queued the refusal's own audit event on
    this session and a refused attempt to remove the last administrator is
    exactly what a security reviewer came to read.

    That refusal applies to `current_user` removing themselves, which is the
    case it is really for: a departing administrator's instinct is to hand
    the keys over by dropping their own row, and doing it in the wrong order
    locks the institution out of its own install.
    """
    with SessionLocal() as session:
        try:
            revoke_system_admin(
                user_id, session=session, revoked_by=current_user.id, source="admin"
            )
        except LookupError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Not a system administrator",
            ) from exc
        except LastSystemAdminError as exc:
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        session.commit()
