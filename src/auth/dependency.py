"""FastAPI dependencies for authenticated routes.

`get_current_user` reads `Authorization: Bearer <jwt>`, validates against
the configured OIDC issuer, and looks up / creates the matching `users`
row. Returns the lightweight `AuthUser` Pydantic model that route
handlers should accept as `Annotated[AuthUser, Depends(...)]`.

The gates build on `get_current_user` and are *factories* — call them at the
use site: `Depends(require_module_admin(Module.IRB_REVIEW))`,
`Depends(require_system_admin())`. Mount them on the router, not on each
route: a router is where a scope is stated once and cannot be forgotten by
the next route somebody adds (`tests/auth/test_router_scoping.py`).

**`require_install_admin` is gone (2026-09-04), not redefined.** It meant
"admin of any module", which made administering one product authority over
the whole install; three privilege escalations arrived through it. It split
in two, and every one of its call sites had to choose: install-wide surfaces
take `require_system_admin()`, and the one surface that genuinely wanted
"admin of something" — the Users screen, where a module admin staffs their
own module — takes `require_any_module_admin()`. Renaming rather than
redefining is the point: a redefinition would have let 36 call sites inherit
a new meaning without anyone reading them.

`AuthSettings.provider` decides how identity ARRIVES (which login flow);
`get_current_user` only decides how an already-established identity is
PRESENTED — a session cookie or a bearer token. Those are different
questions, which is why there is no longer a mode setting choosing between
them: every provider's login ends at the same `user_sessions` row.

When `Settings.auth_enabled` is False, both deps short-circuit to a stub
dev user — useful for `make dev` so the API stays accessible without an
IdP. The stub user is also persisted (or reused) in the `users` table so
that the routes which DO pass `record_event(user_id_fk=...)` name a real
person. That stopped being a foreign-key requirement in migration 0031
(`audit_events.user_id_fk` is a plain column carrying an attribution
snapshot), but it is still what makes the audit row resolve to a name at
all. Persisting the stub is the precondition, not the population: only call
sites that pass `user_id_fk=` populate the column — see
src/api/admin/audit.py.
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
from .roles import Module, ModuleRole, is_super_admin, is_system_admin, roles_for


class AuthUser(BaseModel):
    """Request-scoped, route-handler-visible user. Decoupled from the
    SQLAlchemy model so handlers don't accidentally hold the session."""

    id: str
    subject_id: str
    email: str
    display_name: str | None = None
    institution: str | None = None
    module_roles: dict[Module, ModuleRole] = Field(default_factory=dict)
    #: The whole install. A field, not a property derived from
    #: `module_roles`, because that derivation IS the bug this tier replaced:
    #: `is_install_admin` used to read `ADMIN in module_roles.values()`, so
    #: administering one product conferred authority over everything. It is
    #: read from `system_admins` by `to_auth_user`, per request.
    is_system_admin: bool = False
    #: Vendor elevation. A separate axis from `is_system_admin`, not a higher
    #: rung of it: time-limited, install setup and diagnostics only, and it
    #: does NOT waterfall into the module gates below. Merging the two would
    #: hand a vendor subject data.
    is_super_admin: bool = False

    def has_module(self, module: Module) -> bool:
        """Any role at all in this module — or the system tier, which has
        every role in every module.

        **This is the waterfall, and it is deliberately here rather than in
        the gates.** `require_module_member` and `require_module_admin` are
        not the only readers: `api/admin/users.py::_must_administer` and
        `api/admin/settings.py::_authorize_group_map_change` ask the same two
        questions inside route bodies. A waterfall written into the two gate
        factories would have left those two answering "no" to a system admin,
        which is precisely the shape of bug that arrives when one concept has
        two implementations.
        """
        return self.is_system_admin or module in self.module_roles

    def is_module_admin(self, module: Module) -> bool:
        """Admin of this module, or of the install.

        See :meth:`has_module` for why the waterfall lives here. Note what
        this means for the 404-vs-403 rule: a system admin never gets the
        404 that hides a module from someone with no role in it, because
        there is no module they cannot administer, and hiding a module from
        the person who administers it would be a lie rather than discretion.
        """
        return (
            self.is_system_admin
            or self.module_roles.get(module) is ModuleRole.ADMIN
        )

    def is_any_module_admin(self) -> bool:
        """Admin of *something* — the weakest admin claim in the system.

        This is what `is_install_admin` used to mean, under a name that says
        so. It is the right question only where the surface itself grants
        nothing and a SECOND, per-module check decides what the answer is
        worth — currently three of them: the Users screen, where
        `api/admin/users.py::_must_administer` decides per module which rows
        may be touched; the audit trail, where `visible_scopes` decides per
        module which rows come back; and the admin shell they hang on. It is
        NOT authority over the install; anything install-wide asks
        :func:`require_system_admin` instead.
        """
        return self.is_system_admin or ModuleRole.ADMIN in self.module_roles.values()


def visible_scopes(user: AuthUser) -> list[str] | None:
    """The `audit_events.scope` values `user` may read. `None` means all.

    This lives beside the gates rather than in `audit/scope.py` because it is
    an access rule, and because `audit/scope.py` must not import `auth.roles`
    (which imports `audit.log`, which imports `audit.scope` — see that file's
    docstring). A reader comparing the door with the filter finds both here.

    Three properties, each of which was a privilege path somebody found:

    - **A system admin gets `None`**, the only route to install-wide rows.
      `install` is never appended to the list below, so an admin of every
      module in the enum still cannot reach settings, identity or vendor
      events. That is the sentence the system tier exists to make true, and
      asserting it at the row layer is what keeps it true when a second
      module ships.
    - **ADMIN, not membership.** An analyst holds a role in the module and
      must not read its trail: working on one study is a different privilege
      from reading every study's record. `require_any_module_admin` refuses
      them at the door too, so this is the second of two.
    - **An empty list is returned, never `None`.** A caller with no
      administered module sees no rows rather than every row — see
      `build_query`, which tests `is not None` for exactly this reason.

    Vendor super-admin is absent on purpose: it is a separate axis that does
    not waterfall into the module gates, and a vendor holding no module role
    gets `[]` here as well as a 403 at the door.
    """
    if user.is_system_admin:
        return None
    return sorted(
        module.value
        for module, role in user.module_roles.items()
        if role is ModuleRole.ADMIN
    )


def to_auth_user(row: User) -> AuthUser:
    return AuthUser(
        id=row.id,
        subject_id=row.subject_id,
        email=row.email,
        display_name=row.display_name,
        institution=row.institution,
        module_roles=roles_for(row.id),
        is_system_admin=is_system_admin(row.id),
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
        promoted = maybe_grant_bootstrap_admin(row, session)
        session.commit()
        session.refresh(row)
    if promoted:
        # The bearer door into the bootstrap promotion — `api.auth.
        # _provision_from_identity` is the callback door, and both have to
        # leave an entitlement behind or a recovered install comes back with
        # an administrator and no module mounted. Outside the `with` block:
        # `activate` opens its own session and its audit row carries a real FK
        # to this user.
        from modules.activation import ensure_first_run_entitlement

        ensure_first_run_entitlement(row.id)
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

    A system admin passes without holding a role, because `has_module` says
    so — the waterfall. They therefore never see the 404, which is right: the
    rule protects a fact about what an institution bought from people who
    should not learn it, and the person who administers the install already
    knows.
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
    the module exists, so hiding it from them buys nothing and confuses.

    A system admin passes both checks via `is_module_admin`'s waterfall, so
    neither answer is ever theirs. See `require_module_member` for why that
    is the right reading of the 404 rule rather than a hole in it.
    """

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


def require_system_admin():
    """Administrator of the whole install. The gate for anything no module owns.

    Settings (including how identity is established), retention policy,
    components, signal, environment and vendor access are all install-wide,
    and each is equivalent to authority over every module's records: whoever
    can repoint the IdP can arrive as anyone. So the question is not "do you
    administer something" — it is "do you administer this install", and only
    a `system_admins` row answers yes.

    **403, not 404, and deliberately so.** `require_module_admin` hides a
    module behind 404 from someone with no role in it, because an institution
    that did not buy Consent should not learn it exists from an error code.
    There is no equivalent secret here: `/api/admin` is one install's own
    configuration surface, its existence is not a fact about what was bought,
    and the caller is by construction somebody with an account on this
    install. An unexplained 404 would only leave a module admin unable to
    tell whether they need help or have found a bug.

    Not to be confused with :func:`require_super_admin`, one screen down:
    that is the VENDOR axis — time-limited, setup and diagnostics only, never
    subject data — and neither tier implies the other.
    """

    def _dep(
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.is_system_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="System administrator required",
            )
        return current_user

    return _dep


def require_any_module_admin():
    """Admin of *something*, plus the system tier above it.

    The old `require_install_admin`, renamed so it can never again be
    mistaken for install-wide authority. It gets somebody through a door and
    decides nothing beyond that, so it is only ever half a gate: every
    surface behind it must carry its own per-module check.

    Three surfaces do. `GET /api/admin/users` and the module-role
    grant/revoke routes beside it — a module admin has to be able to staff
    their own module, and `api/admin/users.py::_must_administer` decides per
    module which rows they may touch. The audit trail
    (`api/admin/audit.py`) — `visible_scopes` decides per module which rows
    come back, and `audit_events.scope` is what it filters on. And the admin
    shell those hang on (`api/admin/__init__.py`).

    A gate this weak belongs on nothing that lacks that second check. If a
    surface's *content* is install-wide, or reads one module's records with
    nothing narrowing it, it wants :func:`require_system_admin` or
    :func:`require_module_admin` instead.
    """

    def _dep(
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.is_any_module_admin():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin role required",
            )
        return current_user

    return _dep


def require_super_admin():
    """Live vendor elevation. Records that the privilege was *used*.

    The VENDOR axis, not a rung above :func:`require_system_admin` despite
    the neighbouring name. It is time-limited, covers install setup and
    diagnostics, and reaches no subject data; a system admin does not satisfy
    it and it does not satisfy a system admin's gates.

    The `_used` event is the one a security reviewer cares about: it says
    vendor access was not merely available but exercised, and on what.

    **DECLARED, NOT YET LOAD-BEARING — and say so rather than imply
    otherwise.** As of 2026-09-05 this factory gates no route. The whole
    grant/revoke machinery underneath it is real and tested
    (`api/admin/vendor.py`, `super_admin_grants`, the expiry, the audit
    trail), but nothing consults the resulting privilege, so a live grant
    buys its holder no access and `auth.superadmin_used` cannot fire outside
    `tests/auth/test_router_scoping.py`. Three consequences worth writing
    down, because each was asserted somewhere as though it were false:

    - A `super_admin_grants` row is a record of an institution's *decision*
      to admit the vendor, not an access change. Revoking it takes nothing
      away that was granted.
    - It is **not** a recovery path from a lost system administrator. See
      `auth.roles.LastSystemAdminError`, which used to claim it was.
    - Every install-wide surface that exists today deliberately wants
      :func:`require_system_admin` instead, and `api/admin/modules.py` argues
      the point at its head: an institution must not need the vendor on the
      phone to switch on a product it bought.

    Wiring it is a product decision about what the vendor may see on a live
    install, not a gap to be closed by picking a route. Until that decision
    is made, `tests/auth/test_router_scoping.py::
    test_the_vendor_tier_gates_no_route_yet` pins the emptiness so that
    mounting one is a deliberate act with a failing test attached.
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
            user_id_fk=current_user.id,
            payload={"path": request.url.path, "method": request.method},
        )
        return current_user

    return _dep
