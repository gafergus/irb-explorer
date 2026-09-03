"""User list, and the role endpoint that is deliberately out of order.

Install-wide admin. Listing works; changing a role does not, and says so —
see :func:`patch_role`.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from auth.dependency import require_install_admin
from db.models import User, UserRole
from db.session import SessionLocal

router = APIRouter(
    prefix="/users",
    dependencies=[Depends(require_install_admin())],
)


class UserOut(BaseModel):
    id: str
    subject_id: str
    email: str
    display_name: str | None
    institution: str | None
    role: UserRole
    created_at: datetime
    last_login_at: datetime | None


@router.get("", response_model=list[UserOut])
def list_users() -> list[UserOut]:
    with SessionLocal() as session:
        rows = session.scalars(select(User).order_by(User.created_at)).all()
        return [
            UserOut(
                id=r.id,
                subject_id=r.subject_id,
                email=r.email,
                display_name=r.display_name,
                institution=r.institution,
                role=UserRole(r.role),
                created_at=r.created_at,
                last_login_at=r.last_login_at,
            )
            for r in rows
        ]


@router.patch("/{user_id}/role", status_code=status.HTTP_501_NOT_IMPLEMENTED)
def patch_role(user_id: str) -> None:
    """Refuses. `users.role` no longer controls anything.

    This endpoint used to be how access was granted and taken away. Since
    roles became per-module (`user_module_roles`), writing `users.role` would
    change a column nothing reads: an admin demoting a colleague would watch
    the row flip while that person kept every one of their grants. A revoke
    control that appears to work and does not is worse than none, so this
    refuses in the open until the per-module grant surface exists to replace
    it.

    501 rather than 404 or 405: the endpoint is not gone and the request is
    not malformed — the server has simply stopped implementing it. That is
    the one status that says "come back later" instead of "you asked wrong".
    """
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "Role changes moved to per-module grants and this endpoint is "
            "temporarily unavailable. Changing users.role would no longer "
            "grant or revoke any access."
        ),
    )
