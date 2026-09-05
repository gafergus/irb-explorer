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
from sqlalchemy import select

from auth.dependency import AuthUser, get_current_user, require_any_module_admin
from auth.roles import LastAdminError, Module, ModuleRole, grant_module_role, revoke_module_role
from db.models import User, UserModuleRole, UserRole
from db.session import SessionLocal

router = APIRouter(
    prefix="/users",
    dependencies=[Depends(require_any_module_admin())],
)


class UserOut(BaseModel):
    """What an install admin may learn about everyone else.

    **`subject_id` is deliberately absent (2026-09-04).** It is the raw
    federated identity key — the OIDC ``sub`` — and `sub` is the *whole* of
    how identity is established here: `api/auth.py::_provision_from_identity`
    and `auth/dependency.py::_get_or_create_user` both look a person up by it
    and by nothing else. So handing it to every install admin is handing them
    the one value they would need to impersonate a specific colleague if they
    ever got a directory to assert it — which is precisely the second half of
    the escalation `api/admin/settings.py::_authorize_identity_change` closes
    the first half of. Two gates on the same attack, and this is the cheaper
    one: nothing read it. Not the Users panel, not `AppShell`, not any test
    that asserted on it; `frontend/src/api/admin.ts` merely declared it.

    `id` (the app's own row id) stays, because the role endpoints are
    addressed by it. It is meaningless to an identity provider, which is the
    difference that matters.
    """

    id: str
    email: str
    display_name: str | None
    institution: str | None
    role: UserRole
    created_at: datetime
    last_login_at: datetime | None
    # Real access, alongside the legacy column above. `users.role` no longer
    # controls anything (see `patch_role` below); a Users screen that cannot
    # see `user_module_roles` cannot show who actually holds access, and
    # cannot offer a revoke control for it either — which is exactly the gap
    # this field closes. A person with no grants anywhere gets `{}`, not an
    # absent key, so "no access" and "roles weren't fetched" cannot be
    # confused by a client reading this response.
    module_roles: dict[Module, ModuleRole]


@router.get("", response_model=list[UserOut])
def list_users() -> list[UserOut]:
    with SessionLocal() as session:
        rows = session.scalars(select(User).order_by(User.created_at)).all()
        # One query for every grant, not one per user: `roles_for` (the
        # single-user helper in `auth/roles.py`) would turn this listing
        # into an N+1 as the user table grows.
        role_rows = session.scalars(select(UserModuleRole)).all()
        roles_by_user: dict[str, dict[Module, ModuleRole]] = {}
        for rr in role_rows:
            roles_by_user.setdefault(rr.user_id, {})[Module(rr.module)] = ModuleRole(
                rr.role
            )
        return [
            UserOut(
                id=r.id,
                email=r.email,
                display_name=r.display_name,
                institution=r.institution,
                role=UserRole(r.role),
                created_at=r.created_at,
                last_login_at=r.last_login_at,
                module_roles=roles_by_user.get(r.id, {}),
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
    """The router gate is admin of *something*; this asks for admin of THIS.

    `require_any_module_admin` is what gets somebody through the door of the
    Users screen, and staffing a module needs more than that: an institution
    running both products has two administrations, and letting a Consent
    admin hand out IRB Review admin would erase the distinction per-module
    roles exist to draw. 403 rather than 404 — the caller is an admin here,
    they simply are not an admin of that.

    A system admin passes for every module, because `is_module_admin`
    waterfalls (see `auth/dependency.py::AuthUser.has_module` for why the
    waterfall lives there rather than in the gate factories). That is the
    tier's whole point: somebody has to be able to staff a module whose last
    admin left.
    """
    if not current_user.is_module_admin(module):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Admin of {module.value} required",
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
    here: the upsert (one role per person per module), the audit event, the
    `source` provenance, and — as of this fix — the last-admin lockout guard
    all live there, and none of their absences would fail a test that only
    checked the role landed. The guard lives below this route on purpose: a
    federated login calls `grant_module_role` too, with no route in the
    loop at all, and the invariant has to hold there or not at all.

    409, not 403, on `LastAdminError`: the caller has the right to make this
    change, and would in a moment where somebody else held admin too — what
    is wrong is the resulting state, not the request.
    """
    _must_administer(module, current_user)
    with SessionLocal() as session:
        if session.get(User, user_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No such user"
            )
        try:
            grant_module_role(
                user_id,
                module,
                body.role,
                session=session,
                granted_by=current_user.id,
                source="admin",
            )
        except LastAdminError as exc:
            # Commit anyway: grant_module_role already queued the refusal's
            # own audit event on this session, and the refusal is itself
            # worth keeping even though the change it describes was refused.
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        session.commit()
    return ModuleRoleResponse(user_id=user_id, module=module, role=body.role)


@router.delete("/{user_id}/modules/{module}", response_model=ModuleRoleResponse)
def delete_module_role(
    user_id: str,
    module: Module,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> ModuleRoleResponse:
    """Take the role away, for real.

    Goes through `revoke_module_role` — the row is deleted rather than
    flagged there, because the row IS the access and a revocation that
    leaves it behind is the failure `patch_role` refused to commit — which
    is also where the last-admin guard and the `auth.module_role_revoked`
    audit event (naming who lost access AND, since this fix, who took it
    away) live. See `put_module_role` for why the guard is not here.
    """
    _must_administer(module, current_user)
    with SessionLocal() as session:
        try:
            revoke_module_role(
                user_id,
                module,
                session=session,
                revoked_by=current_user.id,
                source="admin",
            )
        except LookupError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except LastAdminError as exc:
            session.commit()  # persist the refusal's own audit event
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        session.commit()
    return ModuleRoleResponse(user_id=user_id, module=module, role=None)
