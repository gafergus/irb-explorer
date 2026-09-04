"""User list, and the role endpoints — the working one and the retired one.

Install-wide admin gates the router. Access itself is per-module, so the two
endpoints that grant and revoke it are addressed per module:

    PUT    /api/admin/users/{user_id}/modules/{module}   {"role": ...}
    DELETE /api/admin/users/{user_id}/modules/{module}

`PATCH /users/{user_id}/role` is what those replaced, and it stays refused —
see :func:`patch_role`. Two ways to change one thing is how a revoke control
comes to look like it worked while granting nothing.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from audit.log import record_event
from auth.dependency import AuthUser, get_current_user, require_install_admin
from auth.roles import Module, ModuleRole, grant_module_role
from db.models import User, UserModuleRole, UserRole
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


# --- per-module roles: the surface the patch above refused to be -------------


class ModuleRoleRequest(BaseModel):
    role: ModuleRole


class ModuleRoleResponse(BaseModel):
    user_id: str
    module: Module
    role: ModuleRole | None


def _must_administer(module: Module, current_user: AuthUser) -> None:
    """Install admin is admin of *something*; this asks for admin of THIS.

    The router gate (`require_install_admin`) is what an install-wide surface
    needs, and staffing a module is not one: an institution running both
    products has two administrations, and letting a Consent admin hand out
    IRB Review admin would erase the distinction per-module roles exist to
    draw. 403 rather than 404 — the caller is an admin here, they simply are
    not an admin of that.
    """
    if not current_user.is_module_admin(module):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Admin of {module.value} required",
        )


def _refuse_lockout(
    session: Session, *, user_id: str, module: Module, becoming: ModuleRole | None
) -> None:
    """Refuse the change that would leave a module with no administrator.

    Only reachable for the caller's own role today — reaching this endpoint
    at all requires being an admin of the module, so any OTHER admin being
    removed means the remover is still one. It is written against the row
    rather than against "is this me" anyway, because that is the fact that
    actually matters: the guard should survive someone adding a second way
    in (a super-admin path, a CLI) without being re-derived.

    409, not 403: the caller has the right to do this, and would in a moment
    where somebody else held admin too. What is wrong is the resulting state.
    """
    if becoming is ModuleRole.ADMIN:
        return
    current = session.scalar(
        select(UserModuleRole)
        .where(UserModuleRole.user_id == user_id)
        .where(UserModuleRole.module == module.value)
    )
    if current is None or current.role != ModuleRole.ADMIN.value:
        return
    others = session.scalar(
        select(func.count())
        .select_from(UserModuleRole)
        .where(UserModuleRole.module == module.value)
        .where(UserModuleRole.role == ModuleRole.ADMIN.value)
        .where(UserModuleRole.user_id != user_id)
    )
    if not others:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{module.value} would be left with no administrator. Grant "
                "someone else admin of this module first."
            ),
        )


@router.put("/{user_id}/modules/{module}", response_model=ModuleRoleResponse)
def put_module_role(
    user_id: str,
    module: Module,
    body: ModuleRoleRequest,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> ModuleRoleResponse:
    """Grant, or change, this person's role in one module.

    Goes through `grant_module_role` rather than writing `user_module_roles`
    here: the upsert (one role per person per module), the audit event and
    the `source` provenance all live there, and none of their absences would
    fail a test that only checked the role landed.
    """
    _must_administer(module, current_user)
    with SessionLocal() as session:
        if session.get(User, user_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No such user"
            )
        _refuse_lockout(session, user_id=user_id, module=module, becoming=body.role)
        grant_module_role(
            user_id,
            module,
            body.role,
            session=session,
            granted_by=current_user.id,
            source="admin",
        )
        session.commit()
    return ModuleRoleResponse(user_id=user_id, module=module, role=body.role)


@router.delete("/{user_id}/modules/{module}", response_model=ModuleRoleResponse)
def delete_module_role(
    user_id: str,
    module: Module,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> ModuleRoleResponse:
    """Take the role away, for real.

    The row is deleted rather than flagged, because the row IS the access and
    a revocation that leaves it behind is the failure `patch_role` refused to
    commit. What survives is the audit event: `auth.module_role_revoked` says
    the access existed and was taken back, which is the part a trail owes.
    """
    _must_administer(module, current_user)
    with SessionLocal() as session:
        row = session.scalar(
            select(UserModuleRole)
            .where(UserModuleRole.user_id == user_id)
            .where(UserModuleRole.module == module.value)
        )
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No role in {module.value} to revoke",
            )
        _refuse_lockout(session, user_id=user_id, module=module, becoming=None)
        revoked = row.role
        session.delete(row)
        session.flush()
        # `user_id` is the person whose access changed, matching
        # grant_module_role — so a role's grant and its revocation read as one
        # story about one person. Who did it is the request's actor.
        record_event(
            event_type="auth.module_role_revoked",
            user_id=user_id,
            payload={"module": module.value, "role": revoked, "source": "admin"},
            session=session,
        )
        session.commit()
    return ModuleRoleResponse(user_id=user_id, module=module, role=None)
