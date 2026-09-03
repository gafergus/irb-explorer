"""Wraps the existing local username/password auth behind the provider seam.

Local auth (`src/auth/local.py`) is the desktop-app, single-institution
path: `POST /api/auth/local/login` authenticates and creates the
`UserSession` in one step, setting the session cookie there. There is no
separate authorization redirect to begin, so `begin_login` has nothing to
do; `complete_login` reads that same session cookie and resolves it back to
the person the request belongs to, via the existing
`local.get_user_by_session_token` -- not reimplemented here.

Local accounts carry no group directory, so `groups` is always `[]`:
`auth.mapping.map_groups` contributes nothing for a local install, and
whatever role `grant_module_role` assigned directly (e.g. at first-admin
creation, migration 0028) stands unchanged.
"""

from __future__ import annotations

from fastapi import HTTPException, Request, Response, status

from auth import local as local_auth
from auth.providers import ExternalIdentity
from db.session import SessionLocal


class LocalProvider:
    name = "local"

    def begin_login(self, request: Request) -> Response:
        raise NotImplementedError(
            "Local auth authenticates and creates its session in one step "
            "via POST /api/auth/local/login; there is no separate "
            "authorization step to begin."
        )

    def complete_login(self, request: Request) -> ExternalIdentity:
        token = request.cookies.get(local_auth.SESSION_COOKIE_NAME)
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="No local session cookie",
            )
        with SessionLocal() as session:
            user = local_auth.get_user_by_session_token(token, session)
            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or expired local session",
                )
            return ExternalIdentity(
                subject_id=user.subject_id,
                email=user.email,
                display_name=user.display_name,
                groups=[],
            )
