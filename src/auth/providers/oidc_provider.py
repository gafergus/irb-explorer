"""Wraps the existing bearer-token OIDC validator behind the provider seam.

The app's OIDC integration is bearer-token-only (see `src/api/auth.py`'s
module docstring) -- there is no server-side authorization-code redirect
flow yet, so `begin_login` has nothing to redirect to. `complete_login` is
the real work: validate the bearer token via `auth.oidc.validate_token`
(unchanged) and translate its claims into an `ExternalIdentity`, the same
shape every other provider produces. `groups` comes from the `groups`
claim, defaulting to `[]` when the IdP doesn't send one.
"""

from __future__ import annotations

from fastapi import HTTPException, Request, Response, status

from auth.oidc import AuthError, validate_token
from auth.providers import ExternalIdentity


class OIDCProvider:
    name = "oidc"

    def begin_login(self, request: Request) -> Response:
        raise NotImplementedError(
            "OIDC is bearer-token-only in this app; there is no "
            "server-side authorization redirect to begin."
        )

    def complete_login(self, request: Request) -> ExternalIdentity:
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.lower().startswith("bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing bearer token",
            )
        token = auth_header[len("Bearer "):]
        try:
            claims = validate_token(token)
        except AuthError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)
            ) from exc

        return ExternalIdentity(
            subject_id=claims["sub"],
            email=claims["email"],
            display_name=claims.get("name"),
            groups=claims.get("groups") or [],
        )
