"""User list + role management (admin-only)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from audit.log import record_event
from auth.dependency import AuthUser, get_current_user, require_install_admin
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


class RolePatch(BaseModel):
    role: UserRole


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


@router.patch("/{user_id}/role", response_model=UserOut)
def patch_role(
    user_id: str,
    body: RolePatch,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> UserOut:
    if user_id == current_user.id and body.role != UserRole.ADMIN:
        # Prevent the lone admin from demoting themselves and locking the
        # institution out of the admin panel.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot demote yourself; promote another admin first",
        )

    with SessionLocal() as session:
        row = session.get(User, user_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
            )
        previous = row.role
        row.role = body.role
        record_event(
            event_type="auth.role_changed",
            user_id=current_user.id,
            payload={
                "target_user_id": row.id,
                "target_email": row.email,
                "from_role": previous,
                "to_role": body.role,
            },
            session=session,
        )
        session.commit()
        session.refresh(row)
        return UserOut(
            id=row.id,
            subject_id=row.subject_id,
            email=row.email,
            display_name=row.display_name,
            institution=row.institution,
            role=UserRole(row.role),
            created_at=row.created_at,
            last_login_at=row.last_login_at,
        )
