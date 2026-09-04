"""The provider half of the mock IdP: state out, an identity back.

Everything provider-specific stops here. The app sees an `ExternalIdentity`
and nothing else -- which is the point of the seam, and what makes the SAML
slot cheap later.

The token exchange is a direct call into `mockidp.server`, not an HTTP request
to our own process. The dance the browser walks (redirect, form, code,
callback) is real; only the back-channel leg skips the socket, because a mock
that needs the network is a mock that fails on a client's guest wifi.
"""

from __future__ import annotations

import secrets
from urllib.parse import urlencode

from fastapi import HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse

from auth import local as local_auth
from auth.providers import ExternalIdentity

#: The login attempt's nonce, held by the browser. A callback whose `state`
#: does not match this cookie is a callback we did not start.
STATE_COOKIE = "irb_idp_state"
STATE_TTL_SECONDS = 600

AUTHORIZE_PATH = "/mock-idp/authorize"
CALLBACK_PATH = "/api/auth/callback"


class MockProvider:
    name = "mock"

    def begin_login(self, request: Request) -> Response:
        state = secrets.token_urlsafe(24)
        query = urlencode(
            {
                "response_type": "code",
                "client_id": "irb-explorer",
                "scope": "openid email profile groups",
                "redirect_uri": CALLBACK_PATH,
                "state": state,
            }
        )
        response = RedirectResponse(
            f"{AUTHORIZE_PATH}?{query}",
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        )
        response.set_cookie(
            key=STATE_COOKIE,
            value=state,
            httponly=True,
            # Same rule as the session cookie (`auth.local.set_session_cookie`)
            # and for a weaker but real reason: this is the CSRF state the
            # callback compares against, so a plaintext leak of it removes the
            # only thing stopping a forged callback.
            secure=local_auth.session_cookie_is_secure(),
            samesite="lax",
            max_age=STATE_TTL_SECONDS,
            path="/",
        )
        return response

    def complete_login(self, request: Request) -> ExternalIdentity:
        from mockidp.server import claims_for_token, exchange_code

        state = request.query_params.get("state")
        code = request.query_params.get("code")
        expected = request.cookies.get(STATE_COOKIE)
        if not state or not expected or not secrets.compare_digest(state, expected):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Login state did not match. Start the sign-in again.",
            )
        if not code:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="No authorization code.",
            )
        # Raises 401 on a code that was already spent, expired, or never
        # issued for this state -- the exchange is where single use is
        # enforced, and it is enforced by deleting the code.
        claims = claims_for_token(exchange_code(code, state))
        return ExternalIdentity(
            subject_id=claims["sub"],
            email=claims["email"],
            display_name=claims.get("name"),
            groups=list(claims.get("groups") or []),
        )
