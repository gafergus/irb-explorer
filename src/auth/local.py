"""Local username/password auth (AUTH_MODE=local — the desktop app).

Password hashing uses stdlib ``hashlib.scrypt`` deliberately, not
argon2/bcrypt — those are C extensions, and this app already has a fragile
PyInstaller bundle; scrypt is plenty for a single local desktop credential.

Sessions are a real DB table (``UserSession``), not a signed cookie, so
logout actually revokes rather than just expiring client-side.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta

from fastapi import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from audit.log import record_event
from config import get_settings
from db.models import User, UserRole, UserSession

from .roles import Module, ModuleRole, grant_module_role, grant_system_admin

SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
_SALT_BYTES = 16
_HASH_PREFIX = "scrypt"
# hashlib.scrypt's default maxmem (32 MiB) is smaller than what N=2**15,
# r=8 actually needs (~32.01 MiB, i.e. 128*r*(N+2)) — OpenSSL then raises
# "memory limit exceeded". 64 MiB is comfortable headroom for these params.
_SCRYPT_MAXMEM = 64 * 1024 * 1024

SESSION_COOKIE_NAME = "irb_session"
SESSION_TTL = timedelta(days=30)

#: How close to expiry a session has to be before `renew_session` will slide
#: it. 7 of the 30 days, so a session is rewritten at most once every 23 days
#: of continuous use rather than on every request that asks.
#:
#: A threshold is the whole difference between renewal and a write per
#: request. Without one, a client polling `/api/auth/session/renew` turns a
#: read-mostly table into a write on every call, and the audit event that
#: records the extension into a per-request row — the same shape of flood
#: `auth.roles._refusal_is_news` exists to stop. Below the threshold the
#: endpoint still answers 200 and reports the unchanged expiry, so a caller
#: cannot tell whether it is allowed to ask, only whether anything moved.
SESSION_RENEW_WITHIN = timedelta(days=7)

#: Hostnames that are never reachable over TLS, so a `Secure` cookie set for
#: one is a cookie the browser silently discards. `app_hostname` is documented
#: on `config.Settings` as "the public hostname Caddy terminates TLS on", so a
#: deployment that has TLS has already set it to something real; leaving it at
#: the default IS the statement that this is a local, unterminated install.
_NON_TLS_HOSTNAMES = frozenset({"", "localhost", "127.0.0.1", "::1", "[::1]"})


def session_cookie_is_secure() -> bool:
    """Whether the session cookie should carry `Secure`.

    It should, on every real deployment — the cookie IS the session, and
    without this flag a browser will send it over plain HTTP, where a network
    attacker can lift it and be that person for 30 days. It was missing on all
    three paths that set it (federated callback, local login, renewal — the
    last simply copied the first two) until 2026-09-04.

    It must NOT, in two cases, and they are the reason this is a function
    rather than `secure=True` at each call site:

    - ``resolved_auth_mode == "local"`` — the packaged desktop app, which
      serves itself over ``http://127.0.0.1`` on a private port. A `Secure`
      cookie there is dropped by WKWebView and the user cannot sign in at all.
    - ``resolved_auth_mode == "disabled"`` — `make dev` and the suite, which
      have no TLS in front of them either.

    Beyond those, the question is whether TLS terminates in front of this
    process, and `app_hostname` is where this codebase already records that
    answer (see `_NON_TLS_HOSTNAMES`). Same accommodation shape as
    `brand_admin_enabled` / `mock_idp_enabled`: the insecure behaviour is what
    an explicitly-local configuration selects, never what an unconfigured
    production one falls into — a deployment that sets a real hostname gets
    `Secure` without asking for it.
    """
    settings = get_settings()
    if settings.resolved_auth_mode in ("local", "disabled"):
        return False
    return settings.app_hostname.strip().lower() not in _NON_TLS_HOSTNAMES


def set_session_cookie(response: Response, token: str) -> None:
    """Set `irb_session` the one way it is ever set.

    Four call sites wrote these five keyword arguments out longhand
    (`api/auth.py` x3, `api/desktop.py`), which is how `Secure` came to be
    missing from all of them: there was no single place for it to be missing
    FROM. A cookie's flags are a security property of the session, not of the
    route that happens to issue it.
    """
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=session_cookie_is_secure(),
        samesite="lax",
        max_age=int(SESSION_TTL.total_seconds()),
        path="/",
    )


MIN_USERNAME_LENGTH = 3
MIN_PASSWORD_LENGTH = 8

# In-process login-failure backoff, keyed by lowercased username. The desktop
# app is a single process with no shared state to protect beyond this — a
# persistent table would be overkill and would itself need cleanup.
_MAX_FAILURES = 5
_LOCKOUT_WINDOW = timedelta(minutes=15)
_failed_attempts: dict[str, list[datetime]] = {}


def hash_password(password: str) -> str:
    salt = os.urandom(_SALT_BYTES)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=_SCRYPT_MAXMEM,
    )
    return f"{_HASH_PREFIX}${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        prefix, n, r, p, salt_hex, hash_hex = stored.split("$")
        if prefix != _HASH_PREFIX:
            return False
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            maxmem=_SCRYPT_MAXMEM,
        )
        return hmac.compare_digest(derived.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


class LoginError(Exception):
    """Any local-login failure. Deliberately doesn't distinguish "no such
    user" from "wrong password" — avoids username enumeration."""


class LockedOutError(LoginError):
    """Raised when a username has exceeded the failed-attempt threshold."""


def _prune_and_check_lockout(username_key: str) -> None:
    now = datetime.utcnow()
    attempts = [
        t for t in _failed_attempts.get(username_key, []) if now - t < _LOCKOUT_WINDOW
    ]
    _failed_attempts[username_key] = attempts
    if len(attempts) >= _MAX_FAILURES:
        raise LockedOutError(
            "Too many failed login attempts. Try again in "
            f"{_LOCKOUT_WINDOW.seconds // 60} minutes."
        )


def _record_failure(username_key: str) -> None:
    _failed_attempts.setdefault(username_key, []).append(datetime.utcnow())


def _clear_failures(username_key: str) -> None:
    _failed_attempts.pop(username_key, None)


def users_exist(session: Session) -> bool:
    return session.scalar(select(User.id).limit(1)) is not None


def create_local_admin(username: str, password: str, session: Session) -> User:
    """Create the first (and only) local admin account.

    Self-closing: raises ``LookupError`` if any user row already exists.
    This is not a standing admin-creation endpoint — first-user-is-admin is
    enforced here, not by an email-match promotion that can silently no-op.
    """
    username = username.strip()
    if len(username) < MIN_USERNAME_LENGTH:
        raise ValueError(f"Username must be at least {MIN_USERNAME_LENGTH} characters.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if users_exist(session):
        raise LookupError("An admin account already exists.")

    user = User(
        subject_id=f"local:{username}",
        email=f"{username}@local",
        display_name=username,
        institution="Local",
        role=UserRole.ADMIN,
        username=username,
        password_hash=hash_password(password),
    )
    session.add(user)
    session.flush()
    # The row that actually confers the access. `users.role` is on its way
    # out; `user_module_roles` is what the request-layer gates read, and
    # irb_review:admin is the mapping migration 0028 used for every admin it
    # carried across.
    grant_module_role(
        user.id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session, source="setup"
    )
    # And the install itself. Both, not one: the module role is what makes
    # them an IRB Review administrator, and the system row is what lets them
    # configure the install they are the only account on. First run is where
    # system admin #1 comes from -- there is no other path that mints one
    # without an existing system admin to ask.
    grant_system_admin(user.id, session=session, source="setup")
    record_event(
        event_type="auth.local_admin_created",
        user_id=user.id,
        payload={"username": username},
        session=session,
    )
    session.commit()
    session.refresh(user)
    # First run leaves an entitlement behind, not just roles. Absence of a
    # `module_entitlements` row means OFF and `app.py` mounts what is on, so a
    # desktop install whose only account was created here would open to an
    # administrator and no product. AFTER the commit above, deliberately: see
    # `modules.activation.ensure_first_run_entitlement` for why the actor has
    # to be on disk before the entitlement's audit row names them.
    from modules.activation import ensure_first_run_entitlement

    ensure_first_run_entitlement(user.id)
    return user


def authenticate(username: str, password: str, session: Session) -> User:
    """Verify credentials. Returns the User row, or raises LoginError /
    LockedOutError on failure."""
    username_key = username.strip().lower()
    _prune_and_check_lockout(username_key)

    user = session.scalar(select(User).where(User.username == username.strip()))
    if (
        user is None
        or user.password_hash is None
        or not verify_password(password, user.password_hash)
    ):
        _record_failure(username_key)
        raise LoginError("Invalid username or password.")

    _clear_failures(username_key)
    user.last_login_at = datetime.utcnow()
    session.commit()
    session.refresh(user)
    return user


def create_session(user_id: str, session: Session) -> str:
    """Issue a new session, returning the raw token (seen only once — the DB
    stores its sha256 hash, so a DB read alone can't be replayed)."""
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = datetime.utcnow()
    row = UserSession(
        user_id=user_id,
        token_hash=token_hash,
        created_at=now,
        expires_at=now + SESSION_TTL,
    )
    session.add(row)
    session.commit()
    return raw_token


def live_session(
    raw_token: str, session: Session, *, now: datetime | None = None
) -> UserSession | None:
    """The `user_sessions` row this token names, if it is still LIVE.

    One definition of "live" — present, not revoked, not expired — shared by
    the request-time lookup and by renewal, so the two cannot come to disagree
    about which sessions exist. Renewal in particular must never resurrect:
    "extend a session that is valid right now" and "mint one from a token that
    used to be valid" are different powers, and only the first is renewal.
    """
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    row = session.scalar(select(UserSession).where(UserSession.token_hash == token_hash))
    if row is None or row.revoked_at is not None:
        return None
    return None if row.expires_at < (now or datetime.utcnow()) else row


def get_user_by_session_token(raw_token: str, session: Session) -> User | None:
    row = live_session(raw_token, session)
    return None if row is None else session.get(User, row.user_id)


def renew_session(
    raw_token: str, session: Session, *, now: datetime | None = None
) -> tuple[UserSession, bool] | None:
    """Slide a live session's expiry forward. `(row, was_renewed)`, or None.

    None means the token names no live session — expired or revoked — and the
    caller must answer 401 rather than issue anything. That is the property
    that separates this from the `/api/auth/callback` behaviour it replaces:
    that route was unauthenticated and minted a *fresh* 30-day session from
    whatever `irb_session` cookie it was handed, so a session could be carried
    forward forever without its holder ever re-proving identity, and an
    expired one worked as well as a live one.

    `was_renewed` is False when the session is still further than
    `SESSION_RENEW_WITHIN` from expiry: nothing is written, and the caller
    reports the expiry the session already had. Renewal is a sliding window on
    an authenticated request, not a keep-alive to be called in a loop.

    **The new expiry is flushed, not committed** (changed 2026-09-04). This
    used to commit here, which put the renewal on disk *before* the caller
    wrote its `auth.session_renewed` event — so an audit write that failed
    (a chain-head lock timeout, a full disk) left a session extended by 30
    days with nothing in the trail saying it had been. The renewal and the row
    that records it are one fact, and they now commit together, the way every
    other audited write on this branch does: `grant_module_role` queues its
    event on the caller's session, `api/admin/users.py` commits both. The
    flush is what makes `row.expires_at` readable by the caller before that
    commit; an exception anywhere after it rolls the extension back with the
    event.
    """
    moment = now or datetime.utcnow()
    row = live_session(raw_token, session, now=moment)
    if row is None:
        return None
    if row.expires_at - moment > SESSION_RENEW_WITHIN:
        return row, False
    row.expires_at = moment + SESSION_TTL
    session.flush()
    return row, True


def revoke_session(raw_token: str, session: Session) -> None:
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    row = session.scalar(select(UserSession).where(UserSession.token_hash == token_hash))
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.utcnow()
        session.commit()
