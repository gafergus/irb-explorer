"""Authentication endpoints.

- GET /api/auth/me — returns the current authenticated user.
- POST /api/auth/local/login, POST /api/auth/local/logout — username/password
  sign-in for AUTH_MODE=local (the desktop app). Sets/clears the
  ``irb_session`` cookie; see src/auth/local.py for the session model.

Full server-side OIDC redirect/callback flow (login + logout for AUTH_MODE=oidc)
remains a bearer-token-only integration for now — clients hand a token
directly in the Authorization header.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from pydantic import BaseModel

from auth import local as local_auth
from auth.dependency import AuthUser, get_current_user, to_auth_user
from db.session import SessionLocal

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/me", response_model=AuthUser)
def me(current_user: Annotated[AuthUser, Depends(get_current_user)]) -> AuthUser:
    """Identify the caller. Used by the frontend on app load to decide
    whether to render the login flow or the workspace."""
    return current_user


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
