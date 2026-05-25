"""Authentication endpoints.

Currently:
- GET /api/auth/me — returns the current authenticated user.

Full server-side OIDC redirect/callback flow (login + logout endpoints)
will land alongside the admin panel UI in the next slice. For now, clients
hand a Bearer token directly in the Authorization header.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from auth.dependency import AuthUser, get_current_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/me", response_model=AuthUser)
def me(current_user: Annotated[AuthUser, Depends(get_current_user)]) -> AuthUser:
    """Identify the caller. Used by the frontend on app load to decide
    whether to render the login flow or the workspace."""
    return current_user
