"""The three endpoints an OIDC dance actually needs.

`/authorize` (a form, then a redirect carrying a one-time code), `/token`
(exchange it exactly once), `/userinfo` (the claims). The provider in
`auth/providers/mock_provider.py` calls the same functions these routes call
rather than making an HTTP request to this process -- in process means no
network, which is what lets a demo work on a client's guest wifi. The routes
are still real, and still the ones a browser walks: only the back-channel leg
skips the socket.

`/authorize` returns HTML, which the rest of the API never does. It is not the
API: it is a stand-in for the login page the customer's IdP will serve, and a
login page is HTML.
"""

from __future__ import annotations

import html
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Form, Header, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse

from mockidp.db import authenticate_idp_user

router = APIRouter(prefix="/mock-idp", tags=["mock-idp"])

DEFAULT_REDIRECT_URI = "/api/auth/callback"
CODE_TTL = timedelta(minutes=5)
TOKEN_TTL = timedelta(minutes=30)


@dataclass(frozen=True)
class _Grant:
    subject_id: str
    expires_at: datetime


#: Codes are keyed by (code, state) so a code minted for one login attempt
#: cannot be redeemed against another attempt's state. In process and
#: deliberately not persisted: a restart should invalidate every code in
#: flight, which is what a real IdP's short-lived codes amount to anyway.
_CODES: dict[tuple[str, str], _Grant] = {}
_TOKENS: dict[str, _Grant] = {}


def reset_grants() -> None:
    """Forget every code and token (tests, and process-level housekeeping)."""
    _CODES.clear()
    _TOKENS.clear()


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


def checked_redirect_uri(candidate: str) -> str:
    """Refuse anywhere but the one registered redirect URI.

    An unvalidated `redirect_uri` is an open redirect from the app's own
    origin AND authorization-code disclosure: `?redirect_uri=https://evil.test`
    and the code lands in someone else's logs. A real IdP answers this with a
    registered-redirect-URI allowlist, and so does this one -- the allowlist
    has exactly one entry because there is exactly one client.

    An allowlist, not a sanitizer, deliberately. Every "is this string
    same-origin" test has to survive scheme-relative `//host`, backslash forms
    browsers read as scheme-relative, percent-encoded separators, userinfo
    `@`, tabs and newlines; equality against a known-good string has no such
    surface. It also closes the smaller leak a permissive same-origin check
    would leave: a code reflected onto some *other* page of this origin can
    walk out in that page's Referer header.

    Rejected explicitly rather than quietly rewritten to the default, because
    a demo that silently ignores a bad parameter teaches nothing, and 400 is
    what OAuth requires here -- never a redirect, since redirecting is the
    thing being abused.
    """
    if candidate != DEFAULT_REDIRECT_URI:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"redirect_uri must be {DEFAULT_REDIRECT_URI}",
        )
    return candidate


def _expire(store: dict[Any, _Grant], now: datetime) -> None:
    for key in [k for k, grant in store.items() if grant.expires_at <= now]:
        del store[key]


def issue_code(subject_id: str, state: str) -> str:
    now = datetime.utcnow()
    _expire(_CODES, now)
    code = secrets.token_urlsafe(24)
    _CODES[(code, state)] = _Grant(subject_id=subject_id, expires_at=now + CODE_TTL)
    return code


def exchange_code(code: str, state: str) -> str:
    """Spend a code once, returning an access token.

    `pop`, not a "used" flag: a replay must find nothing at all, and a row
    marked used is a row someone can unmark.
    """
    now = datetime.utcnow()
    _expire(_CODES, now)
    grant = _CODES.pop((code, state), None)
    if grant is None:
        raise _unauthorized("Authorization code is invalid, expired, or already used")
    token = secrets.token_urlsafe(32)
    _TOKENS[token] = _Grant(subject_id=grant.subject_id, expires_at=now + TOKEN_TTL)
    return token


def claims_for_token(token: str) -> dict[str, Any]:
    now = datetime.utcnow()
    _expire(_TOKENS, now)
    grant = _TOKENS.get(token)
    if grant is None:
        raise _unauthorized("Access token is invalid or expired")
    with_user = _claims_for_subject(grant.subject_id)
    if with_user is None:
        raise _unauthorized("No such directory user")
    return with_user


def _claims_for_subject(subject_id: str) -> dict[str, Any] | None:
    from sqlalchemy import select

    from mockidp.db import IdpUser, idp_session

    with idp_session() as session:
        row = session.scalar(select(IdpUser).where(IdpUser.subject_id == subject_id))
        if row is None:
            return None
        return {
            "sub": row.subject_id,
            "email": row.email,
            "name": row.display_name,
            "groups": list(row.groups or []),
        }


_FORM = """<!doctype html>
<title>Mock IdP</title>
<h1>Mock identity provider</h1>
<p>Not the application. This stands in for your institution's IdP.</p>
<form method="post" action="/mock-idp/authorize">
  <input type="hidden" name="state" value="{state}">
  <input type="hidden" name="redirect_uri" value="{redirect_uri}">
  <label>Email <input name="username" autocomplete="username"></label>
  <label>Password <input name="password" type="password"
    autocomplete="current-password"></label>
  <button type="submit">Sign in</button>
</form>
"""


@router.get("/authorize", response_class=HTMLResponse)
def authorize_form(
    state: str = "",
    redirect_uri: str = DEFAULT_REDIRECT_URI,
) -> HTMLResponse:
    return HTMLResponse(
        _FORM.format(
            state=html.escape(state),
            redirect_uri=html.escape(checked_redirect_uri(redirect_uri)),
        )
    )


@router.post("/authorize")
def authorize_submit(
    username: Annotated[str, Form()],
    password: Annotated[str, Form()],
    state: Annotated[str, Form()],
    redirect_uri: Annotated[str, Form()] = DEFAULT_REDIRECT_URI,
) -> RedirectResponse:
    """Credentials in, a one-time code back at the redirect URI.

    A failed sign-in mints nothing -- there is no code to leak, replay or
    forget to clean up.
    """
    # Checked BEFORE the credential and before a code exists: a request that
    # names somewhere to send a code is refused whether or not the password
    # was right, so there is never a code in flight to a rejected address.
    target = checked_redirect_uri(redirect_uri)
    user = authenticate_idp_user(username, password)
    if user is None:
        raise _unauthorized("Invalid username or password")
    code = issue_code(user.subject_id, state)
    separator = "&" if "?" in target else "?"
    return RedirectResponse(
        f"{target}{separator}code={code}&state={state}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/token")
def token(
    code: Annotated[str, Form()],
    state: Annotated[str, Form()],
) -> dict[str, Any]:
    return {
        "access_token": exchange_code(code, state),
        "token_type": "Bearer",
        "expires_in": int(TOKEN_TTL.total_seconds()),
    }


@router.get("/userinfo")
def userinfo(
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized("Bearer token required")
    return claims_for_token(authorization[len("bearer ") :].strip())


__all__ = [
    "checked_redirect_uri",
    "claims_for_token",
    "exchange_code",
    "issue_code",
    "reset_grants",
    "router",
]
