"""FastAPI dependencies for authenticated routes.

`get_current_user` reads `Authorization: Bearer <jwt>`, validates against
the configured OIDC issuer, and looks up / creates the matching `users`
row. Returns the lightweight `AuthUser` Pydantic model that route
handlers should accept as `Annotated[AuthUser, Depends(...)]`.

`require_admin` builds on `get_current_user` and 403s for non-admin users;
mount it on settings/* and any other admin-only route.

When `Settings.auth_enabled` is False, both deps short-circuit to a stub
dev user — useful for `make dev` so the API stays accessible without an
IdP. The stub user is also persisted (or reused) in the `users` table so
that the routes which DO pass `record_event(user_id_fk=...)` have a real
`users.id` to reference (audit_events.user_id_fk is a FK). Persisting the
stub is the precondition, not the population: only call sites that pass
`user_id_fk=` populate the column — see src/api/admin/audit.py.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, cast

from fastapi import Cookie, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from audit.log import record_event
from config import get_settings
from db.models import CONTENT_REVIEWER_ROLES, User, UserRole
from db.session import SessionLocal

from . import local as local_auth
from .bootstrap import maybe_grant_bootstrap_admin
from .oidc import AuthError, validate_token


class AuthUser(BaseModel):
    """Request-scoped, route-handler-visible user. Decoupled from the
    SQLAlchemy model so handlers don't accidentally hold the session."""

    id: str
    subject_id: str
    email: str
    display_name: str | None = None
    institution: str | None = None
    role: UserRole

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN

    @property
    def is_content_reviewer(self) -> bool:
        """May change what every future review sees — the KB, the house voice.

        True for `reviewer` and for `admin`. See `require_content_reviewer`.
        """
        return self.role in CONTENT_REVIEWER_ROLES


def to_auth_user(row: User) -> AuthUser:
    return AuthUser(
        id=row.id,
        subject_id=row.subject_id,
        email=row.email,
        display_name=row.display_name,
        institution=row.institution,
        role=UserRole(row.role),
    )


def _get_or_create_user(claims: dict[str, Any]) -> User:
    """Upsert the User row keyed by OIDC `sub`. Updates email / display name
    / institution on every login (institutional changes happen). Bumps
    last_login_at. Promotes the bootstrap admin on first matching login."""
    subject_id = cast(str, claims["sub"])
    email = cast(str, claims["email"])
    display_name = (
        claims.get("name") or claims.get("preferred_username") or None
    )
    # Institution comes from a custom claim some IdPs include; we fall back
    # to the email domain so we always have something.
    institution = claims.get("institution") or claims.get("organization")
    if not institution and "@" in email:
        institution = email.split("@", 1)[1]

    with SessionLocal() as session:
        row = session.scalar(select(User).where(User.subject_id == subject_id))
        if row is None:
            row = User(
                subject_id=subject_id,
                email=email,
                display_name=display_name,
                institution=institution,
                role=UserRole.USER,
            )
            session.add(row)
            session.flush()
            record_event(
                event_type="auth.user_created",
                user_id=row.id,
                payload={
                    "subject_id": subject_id,
                    "email": email,
                    "institution": institution,
                },
                session=session,
            )
        else:
            row.email = email
            row.display_name = display_name
            if institution:
                row.institution = institution
        row.last_login_at = datetime.utcnow()
        maybe_grant_bootstrap_admin(row, session)
        session.commit()
        session.refresh(row)
        return row


def _dev_user() -> AuthUser:
    """Stub user used when AUTH_ENABLED=False. Persisted (idempotently) so the
    audit_events.user_id_fk FK resolves end-to-end in dev."""
    settings = get_settings()
    email = settings.bootstrap_admin_email or "dev@local"
    subject_id = f"dev:{email}"
    fake_claims = {
        "sub": subject_id,
        "email": email,
        "name": "Dev User",
        "institution": "Local Dev",
    }
    row = _get_or_create_user(fake_claims)
    return to_auth_user(row)


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
    irb_session: Annotated[str | None, Cookie()] = None,
) -> AuthUser:
    """FastAPI dependency: returns the authenticated user, or raises 401.

    Dispatches on ``Settings.resolved_auth_mode``:
    - "disabled" — stub dev user (make dev / tests).
    - "local" — session cookie set by POST /api/auth/local/login (the
      desktop app).
    - "oidc" — `Authorization: Bearer <jwt>` (server deploys).
    """
    mode = get_settings().resolved_auth_mode
    if mode == "disabled":
        return _dev_user()

    if mode == "local":
        if not irb_session:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Not signed in",
            )
        with SessionLocal() as session:
            row = local_auth.get_user_by_session_token(irb_session, session)
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Session expired or revoked",
                )
            return to_auth_user(row)

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization[len("bearer ") :].strip()
    try:
        claims = validate_token(token)
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    row = _get_or_create_user(claims)
    return to_auth_user(row)


def require_admin(
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> AuthUser:
    """FastAPI dependency: as `get_current_user`, but 403 for non-admins."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required",
        )
    return current_user


def require_content_reviewer(
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> AuthUser:
    """403 unless the caller is a `reviewer` OR an `admin`.

    Gates the surfaces that change what every future review sees: the
    institution knowledge base, and the house-voice addendum that shapes all
    generated prose.

    Added 2026-08-15. SME ask 4.3 Q2 asked whether the software should grow a
    subject-matter reviewer role distinct from system administrator, and
    answered "Yes." Before it, the person who administered the software was
    also the person who decided what the system was taught and how letters
    read — at an IRB those are not the same person.

    Admin is included because an admin can already reach these settings. The
    point of the reviewer role is to let an institution grant this WITHOUT
    granting admin, per the SME's "the IRB director or designee".

    This is not separation of duties. Ask 4.3 Q3 asked whether an analyst may
    approve their own proposal and answered "Analyst can approve it
    themselves" — so do not add a different-person rule on top of this.
    """
    if current_user.role not in CONTENT_REVIEWER_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reviewer or admin role required",
        )
    return current_user
