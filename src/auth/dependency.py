"""FastAPI dependencies for authenticated routes.

`get_current_user` reads `Authorization: Bearer <jwt>`, validates against
the configured OIDC issuer, and looks up / creates the matching `users`
row. Returns the lightweight `AuthUser` Pydantic model that route
handlers should accept as `Annotated[AuthUser, Depends(...)]`.

The gates build on `get_current_user` and are *factories* — call them at the
use site: `Depends(require_module_admin(Module.IRB_REVIEW))`,
`Depends(require_install_admin())`. Mount them on the router, not on each
route: a router is where a scope is stated once and cannot be forgotten by
the next route somebody adds (`tests/auth/test_router_scoping.py`).

`AuthSettings.provider` decides how identity ARRIVES (which login flow);
`get_current_user` only decides how an already-established identity is
PRESENTED — a session cookie or a bearer token. Those are different
questions, which is why there is no longer a mode setting choosing between
them: every provider's login ends at the same `user_sessions` row.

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

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from audit.log import record_event
from config import get_settings
from db.models import User, UserRole
from db.session import SessionLocal

from . import local as local_auth
from .bootstrap import maybe_grant_bootstrap_admin
from .mapping import apply_group_map
from .oidc import AuthError, validate_token
from .roles import Module, ModuleRole, is_super_admin, roles_for


class AuthUser(BaseModel):
    """Request-scoped, route-handler-visible user. Decoupled from the
    SQLAlchemy model so handlers don't accidentally hold the session."""

    id: str
    subject_id: str
    email: str
    display_name: str | None = None
    institution: str | None = None
    module_roles: dict[Module, ModuleRole] = Field(default_factory=dict)
    is_super_admin: bool = False

    def has_module(self, module: Module) -> bool:
        """Any role at all in this module."""
        return module in self.module_roles

    def is_module_admin(self, module: Module) -> bool:
        return self.module_roles.get(module) is ModuleRole.ADMIN

    @property
    def is_install_admin(self) -> bool:
        """Admin of *something*, which is what install-wide surfaces need.

        Settings, components, retention and vendor access are not owned by one
        module, and requiring admin of a specific module would lock out an
        institution that only bought the other one.

        **Read the "of something" literally.** This is the weakest admin claim
        in the system: an admin of Consent alone satisfies it in full. It is
        therefore only ever the right gate for a surface whose *content* is
        install-wide too — configuration, not protocol records. A surface that
        reads or exports one module's data must ask for
        :func:`require_module_admin` of that module, however install-wide the
        surface's URL looks. The audit trail was gated on this property until
        2026-09-04 and is the worked example of getting that wrong; see
        `api/admin/audit.py`'s docstring and
        `tests/auth/test_install_admin_scope.py`, which pins both halves of
        what a Consent-only admin can and cannot reach.
        """
        return ModuleRole.ADMIN in self.module_roles.values()


def to_auth_user(row: User) -> AuthUser:
    return AuthUser(
        id=row.id,
        subject_id=row.subject_id,
        email=row.email,
        display_name=row.display_name,
        institution=row.institution,
        module_roles=roles_for(row.id),
        is_super_admin=is_super_admin(row.id),
    )


def _get_or_create_user(claims: dict[str, Any]) -> User:
    """Upsert the User row keyed by OIDC `sub`. Updates email / display name
    / institution on every login (institutional changes happen). Bumps
    last_login_at. Applies the directory's group map. Promotes the bootstrap
    admin on first matching login.

    **The group map was added here on 2026-09-04.** This is the bearer-token
    door into a user row; `api.auth._provision_from_identity` is the callback
    door, and only that one applied `map_groups`. Under the `oidc` provider —
    where clients hand a token straight to the API and never walk the
    callback — a directory group change therefore had no effect at all, while
    design.md §16.5 said a federated login was a second way to change
    someone's role. Both doors now call the same
    `auth.mapping.apply_group_map`, so there is one answer to "what do this
    institution's groups mean" rather than one per code path.

    It failed closed before the fix (a stale map kept a role, never granted
    one), which is why this is a correctness fix and not a security one — but
    a revocation that lands only on the door someone did not use is not a
    revocation.
    """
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
        # The `groups` claim, if this IdP sends one. Absent claim -> `[]` ->
        # `map_groups` returns `{}` -> nothing granted and nothing revoked.
        apply_group_map(row.id, list(claims.get("groups") or []), session)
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


def _user_from_session_cookie(token: str) -> AuthUser | None:
    """The `irb_session` cookie, resolved. `None` for expired or revoked."""
    with SessionLocal() as session:
        row = local_auth.get_user_by_session_token(token, session)
        return None if row is None else to_auth_user(row)


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
    irb_session: Annotated[str | None, Cookie()] = None,
) -> AuthUser:
    """FastAPI dependency: returns the authenticated user, or raises 401.

    Dispatches on the *credential presented*, not on a mode setting:

    - Auth switched off entirely (``AUTH_MODE=disabled`` / ``AUTH_ENABLED``
      false) — stub dev user, for `make dev` and the suite at large.
    - An ``irb_session`` cookie — a real `user_sessions` row. **Whichever
      provider opened it.** Local password sign-in opens one; so does the
      federated callback in `api/auth.py`. A session is the app's own object;
      which door someone came through is not a property of it.
    - ``Authorization: Bearer <jwt>`` — the OIDC integration for clients that
      hand a token straight to the API and never walk /login at all.

    This used to branch on ``Settings.resolved_auth_mode``, which meant
    ``AUTH_MODE`` and ``AuthSettings.provider`` were two switches answering
    one question — and disagreeing: ``provider=mock`` under ``AUTH_MODE=oidc``
    completed the whole OIDC dance and then 401'd every subsequent request,
    because the cookie was only consulted in local mode. ``AuthSettings.
    provider`` is now the only thing that decides how identity arrives;
    ``AUTH_MODE`` no longer has a vote here. See
    `tests/auth/test_first_run.py::test_a_provider_session_authenticates_whatever_auth_mode_says`.

    A stale cookie does not shadow a valid bearer token: the token is tried
    before the cookie's failure is reported, so a client holding both is
    authenticated by the one that still works.
    """
    if get_settings().resolved_auth_mode == "disabled":
        return _dev_user()

    if irb_session:
        user = _user_from_session_cookie(irb_session)
        if user is not None:
            return user

    if not authorization or not authorization.lower().startswith("bearer "):
        if irb_session:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session expired or revoked",
            )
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


def require_module_member(module: Module):
    """Any role in `module`. 404, not 403, when the caller has none.

    404 because a 403 tells a caller the feature exists. An institution that
    did not buy Consent should not learn about it from an error code.
    """

    def _dep(
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.has_module(module):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
        return current_user

    return _dep


def require_module_admin(module: Module):
    """Admin of `module`. 404 when the caller is not in the module at all,
    403 when they are in it but only as an analyst — an analyst already knows
    the module exists, so hiding it from them buys nothing and confuses."""

    def _dep(
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.has_module(module):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
        if not current_user.is_module_admin(module):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Admin of {module.value} required",
            )
        return current_user

    return _dep


def require_install_admin():
    """Admin of any module, for surfaces no module owns.

    Settings, retention, components and vendor access are install-wide.
    Requiring admin of a *specific* module here would lock out an institution
    that bought only the other one.

    Not for surfaces that read a module's records — see
    :attr:`AuthUser.is_install_admin` for why, and for the one that was
    mis-gated on it.
    """

    def _dep(
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.is_install_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin role required",
            )
        return current_user

    return _dep


def require_super_admin():
    """Live vendor elevation. Records that the privilege was *used*.

    The `_used` event is the one a security reviewer cares about: it says
    vendor access was not merely available but exercised, and on what.
    """

    def _dep(
        request: Request,
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.is_super_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Vendor access required",
            )
        record_event(
            event_type="auth.superadmin_used",
            user_id=current_user.id,
            payload={"path": request.url.path, "method": request.method},
        )
        return current_user

    return _dep
