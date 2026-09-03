"""Authentication endpoints.

- GET /api/auth/me — returns the current authenticated user.
- GET /api/auth/login, GET /api/auth/callback — the federated round trip, one
  pair of routes for every provider. Both delegate to
  ``auth.providers.active_provider()``; nothing here knows which provider is
  configured, which is what keeps a demo on the same code path as a customer.
- POST /api/auth/local/login, POST /api/auth/local/logout — username/password
  sign-in for AUTH_MODE=local (the desktop app). Sets/clears the
  ``irb_session`` cookie; see src/auth/local.py for the session model.

A successful callback opens the *same* session the local login opens — a real
``user_sessions`` row and the ``irb_session`` cookie — so logout, revocation
and expiry behave identically however someone signed in.

The bearer-token integration for AUTH_MODE=oidc is unchanged: clients that
hand a token directly in the Authorization header never touch these routes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from audit.log import record_event
from auth import local as local_auth
from auth.bootstrap import maybe_grant_bootstrap_admin
from auth.dependency import AuthUser, get_current_user, to_auth_user
from auth.mapping import map_groups
from auth.providers import ExternalIdentity, active_provider
from auth.roles import grant_module_role
from db.models import User, UserRole
from db.session import SessionLocal

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/me", response_model=AuthUser)
def me(current_user: Annotated[AuthUser, Depends(get_current_user)]) -> AuthUser:
    """Identify the caller. Used by the frontend on app load to decide
    whether to render the login flow or the workspace."""
    return current_user


@router.get("/login")
def login(request: Request) -> Response:
    """Start the federated round trip with whichever provider is configured."""
    return active_provider().begin_login(request)


@router.get("/callback")
def callback(request: Request) -> Response:
    """Finish it: claims in, a signed-in session out.

    Every failure the provider can see — a state that does not match, a code
    already spent, no code at all — surfaces as 401 from ``complete_login``.
    """
    identity = active_provider().complete_login(request)
    with SessionLocal() as session:
        user = _provision_from_identity(identity, session)
        token = local_auth.create_session(user.id, session)

    response = RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        key=local_auth.SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=int(local_auth.SESSION_TTL.total_seconds()),
        path="/",
    )
    return response


def _provision_from_identity(identity: ExternalIdentity, session: Session) -> User:
    """Upsert the app user the claims describe, and apply their group map.

    The directory is authoritative for who someone is (email, display name)
    and for what groups they are in; ``map_groups`` — not this function — is
    what decides what a group *means*, and it is settings-owned so an
    institution can edit it without a release.
    """
    row = session.scalar(select(User).where(User.subject_id == identity.subject_id))
    if row is None:
        row = User(
            subject_id=identity.subject_id,
            email=identity.email,
            display_name=identity.display_name,
            institution=_institution_from(identity.email),
            role=UserRole.USER,
        )
        session.add(row)
        session.flush()
        record_event(
            event_type="auth.user_created",
            user_id=row.id,
            payload={"subject_id": identity.subject_id, "email": identity.email},
            session=session,
        )
    else:
        row.email = identity.email
        row.display_name = identity.display_name
    row.last_login_at = datetime.utcnow()

    # `granted_by` stays null and `source="idp"` says why: it is a users.id
    # FK, and no *person* granted this — the directory did. `grant_module_role`
    # is silent and leaves the row alone when the claims agree with the role
    # already held, so a login cannot quietly overwrite a human grantor's
    # attribution; when the claims genuinely change someone's role it records
    # `auth.module_role_changed` naming the role it replaced.
    for module, role in map_groups(identity.groups).items():
        grant_module_role(row.id, module, role, session=session, source="idp")
    maybe_grant_bootstrap_admin(row, session)

    session.commit()
    session.refresh(row)
    return row


def _institution_from(email: str) -> str | None:
    return email.split("@", 1)[1] if "@" in email else None


class LocalLoginRequest(BaseModel):
    username: str
    password: str


@router.post("/local/login", response_model=AuthUser)
def local_login(body: LocalLoginRequest, response: Response) -> AuthUser:
    """Username/password sign-in for AUTH_MODE=local (the desktop app)."""
    with SessionLocal() as session:
        try:
            user = local_auth.authenticate(body.username, body.password, session)
        except local_auth.LockedOutError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        except local_auth.LoginError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)
            ) from exc

        token = local_auth.create_session(user.id, session)
        response.set_cookie(
            key=local_auth.SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            max_age=int(local_auth.SESSION_TTL.total_seconds()),
            path="/",
        )
        return to_auth_user(user)


@router.post("/local/logout")
def local_logout(
    response: Response,
    irb_session: Annotated[str | None, Cookie()] = None,
) -> dict:
    if irb_session:
        with SessionLocal() as session:
            local_auth.revoke_session(irb_session, session)
    response.delete_cookie(key=local_auth.SESSION_COOKIE_NAME, path="/")
    return {"ok": True}
