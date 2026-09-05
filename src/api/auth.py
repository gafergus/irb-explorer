"""Authentication endpoints.

- GET /api/auth/me — returns the current authenticated user.
- GET /api/auth/provider — what the login page asks before it renders: which
  door is this, and is there still a first-run door at all. Unauthenticated,
  because nobody is signed in when it is asked.
- GET /api/auth/login, GET /api/auth/callback — the federated round trip, one
  pair of routes for every provider. Both delegate to
  ``auth.providers.active_provider()``; nothing here knows which provider is
  configured, which is what keeps a demo on the same code path as a customer.
  A provider with no round trip answers **501 on both legs** — ``local`` does,
  and the sentence it returns names the door that works instead.
- POST /api/auth/setup — first run, and only under ``mock``. It 404s the
  moment any user exists, and never comes back.
- POST /api/auth/local/login, POST /api/auth/local/logout — username/password
  sign-in for AUTH_MODE=local (the desktop app). Sets/clears the
  ``irb_session`` cookie; see src/auth/local.py for the session model.
- POST /api/auth/session/renew — a sliding expiry on the session the caller
  is *already* signed in with. Every provider's login ends at a
  ``user_sessions`` row, so this is one route for all of them. It replaces
  the renewal that used to fall out of ``/api/auth/callback`` under ``local``
  — see that route's docstring for what was wrong with it, and this one's for
  what makes this different.

A successful callback opens the *same* session the local login opens — a real
``user_sessions`` row and the ``irb_session`` cookie — so logout, revocation
and expiry behave identically however someone signed in.

The bearer-token integration for AUTH_MODE=oidc still needs none of these
routes: clients that hand a token directly in the Authorization header are
provisioned by ``auth.dependency._get_or_create_user`` instead — which, since
2026-09-04, applies the same ``auth.mapping.apply_group_map`` this file's
callback does, so a directory group change reaches a bearer client that never
walks the callback.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from audit.log import record_event
from auth import local as local_auth
from auth.bootstrap import maybe_grant_bootstrap_admin
from auth.dependency import AuthUser, get_current_user, to_auth_user
from auth.mapping import apply_group_map
from auth.providers import ExternalIdentity, active_provider
from auth.roles import (
    Module,
    ModuleRole,
    grant_module_role,
    grant_system_admin,
)
from db.models import User, UserRole
from db.session import SessionLocal

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/me", response_model=AuthUser)
def me(current_user: Annotated[AuthUser, Depends(get_current_user)]) -> AuthUser:
    """Identify the caller. Used by the frontend on app load to decide
    whether to render the login flow or the workspace."""
    return current_user


#: Why a provider has no federated round trip, in words an operator can act
#: on. `LocalProvider` and `OIDCProvider` both raise `NotImplementedError`
#: from `begin_login` — correctly, since neither has a redirect leg — and an
#: unconfigured install resolves to `LocalProvider`, so this is the login page
#: a fresh deployment actually reaches. `LocalProvider.complete_login` raises
#: it too, so the same sentences serve both legs.
_NO_REDIRECT_FLOW = {
    "local": (
        "No federated identity provider is configured for this install, so "
        "there is no sign-in page to redirect to. Set the auth provider "
        "(Admin -> Auth, or AuthSettings.provider) to your institution's "
        "OIDC provider. The desktop app signs in at POST /api/auth/local/login "
        "instead."
    ),
    "oidc": (
        "This install's OIDC integration is bearer-token only: there is no "
        "server-side authorization redirect. Present the token your identity "
        "provider issued as 'Authorization: Bearer <token>' on API requests."
    ),
}


@router.get("/login")
def login(request: Request) -> Response:
    """Start the federated round trip with whichever provider is configured.

    A provider with no redirect leg answers with 501 and a sentence naming
    what is unconfigured. It used to be an uncaught `NotImplementedError`,
    which is a 500 on the login page of a fresh install — the worst possible
    place to say nothing at all.
    """
    provider = active_provider()
    try:
        return provider.begin_login(request)
    except NotImplementedError as exc:
        raise _no_federated_flow(provider.name) from exc


def _no_federated_flow(provider_name: str) -> HTTPException:
    """The 501 both legs raise when the active provider has no round trip.

    One function so `/login` and `/callback` cannot come to disagree about
    what an operator is told; the sentence names the door that does work for
    that provider.
    """
    return HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=_NO_REDIRECT_FLOW.get(
            provider_name,
            f"The {provider_name} provider has no federated sign-in flow.",
        ),
    )


@router.get("/callback")
def callback(request: Request) -> Response:
    """Finish it: claims in, a signed-in session out.

    Every failure the provider can see — a state that does not match, a code
    already spent, no code at all — surfaces as 401 from ``complete_login``.

    **This route is unauthenticated and provider-agnostic**, so what it does
    is entirely the active provider's answer to one question: who is this
    request from? Each of the three answers differently. `mock` is covered by
    `tests/mockidp/test_oidc_roundtrip.py`; the other two, which had no
    coverage at all until 2026-09-04, by
    `tests/auth/test_callback_providers.py`:

    - ``mock`` — spends a one-time authorization code. The real round trip.
    - ``oidc`` — validates the ``Authorization: Bearer`` token and exchanges
      it for a browser session. Legitimate: the token proves the identity as
      completely as a code does, and this is how a browser client of a
      bearer-only integration gets a cookie. An absent or invalid token is
      401, never a session.
    - ``local`` — **501**, because there is no round trip to finish. It used
      to accept the caller's existing ``irb_session`` cookie and mint a fresh
      one from it, which turned an unauthenticated endpoint into unlimited
      session renewal without re-authentication (and re-ran
      ``maybe_grant_bootstrap_admin`` on every call). See
      `auth/providers/local_provider.py` for the full note. ``local`` is the
      fallback for an install that has configured nothing, so that was the
      default deployment's behaviour, not an exotic one.

      **Renewal itself was wanted; this route was never the way to do it.**
      It is back as ``POST /api/auth/session/renew`` — authenticated, on the
      session row, sliding rather than minting. This leg stays 501: it is the
      OIDC redirect handler, and ``local`` has no OIDC dance to finish.

    A provider that raises ``NotImplementedError`` here gets the same 501 and
    the same operator-facing sentence ``/login`` gives, via
    ``_no_federated_flow``.
    """
    provider = active_provider()
    try:
        identity = provider.complete_login(request)
    except NotImplementedError as exc:
        raise _no_federated_flow(provider.name) from exc
    with SessionLocal() as session:
        user = _provision_from_identity(identity, session)
        token = local_auth.create_session(user.id, session)

    response = RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    local_auth.set_session_cookie(response, token)
    return response


def _provision_from_identity(identity: ExternalIdentity, session: Session) -> User:
    """Upsert the app user the claims describe, and apply their group map.

    The directory is authoritative for who someone is (email, display name)
    and for what groups they are in; ``map_groups`` — not this function — is
    what decides what a group *means*, and it is settings-owned so an
    institution can edit it without a release.
    """
    row = session.scalar(select(User).where(User.subject_id == identity.subject_id))
    if row is None:
        row = User(
            subject_id=identity.subject_id,
            email=identity.email,
            display_name=identity.display_name,
            institution=_institution_from(identity.email),
            role=UserRole.USER,
        )
        session.add(row)
        session.flush()
        record_event(
            event_type="auth.user_created",
            user_id=row.id,
            payload={"subject_id": identity.subject_id, "email": identity.email},
            session=session,
        )
    else:
        row.email = identity.email
        row.display_name = identity.display_name
    row.last_login_at = datetime.utcnow()

    # `apply_group_map` is shared with `auth.dependency._get_or_create_user`
    # (the bearer path) so both doors into a user row apply the same map —
    # see its docstring for why that was not always true, and for the
    # silent-when-unchanged and last-admin-refusal behaviour it relies on.
    apply_group_map(row.id, identity.groups, session)
    promoted = maybe_grant_bootstrap_admin(row, session)

    session.commit()
    session.refresh(row)
    if promoted:
        # The bootstrap promotion is a first run (or a recovery from having
        # lost one), and it used to grant roles and stop — leaving an
        # administrator on an install with no module switched on. Only on the
        # promotion: calling this on every sign-in would let the next person
        # through the door undo a deliberate disable. After the commit, so the
        # actor the entitlement's audit row names is on disk.
        #
        # `auth.dependency._get_or_create_user` is the OTHER door into the same
        # promotion (a bearer token, never walking this callback) and is wired
        # identically. Fixing one is not fixing it.
        from modules.activation import ensure_first_run_entitlement

        ensure_first_run_entitlement(row.id)
    return row


def _institution_from(email: str) -> str | None:
    return email.split("@", 1)[1] if "@" in email else None


class ProviderInfo(BaseModel):
    """What the login page needs to render itself, and nothing else."""

    provider: str
    #: Whether POST /api/auth/setup would be accepted right now. Deliberately
    #: defined as "would that call work" rather than "does this install look
    #: new" — one fact, computed one way, so the page and the endpoint cannot
    #: disagree about whether first run is over.
    setup_required: bool


def _provider_name() -> str:
    """The active provider's name, never raising.

    `active_provider()` reads the encrypted settings store, which needs the
    Fernet key and a migrated database — neither guaranteed on an install that
    has not finished starting. The login page is exactly the page someone
    loads in that state, so an unanswerable question is answered "local": the
    offline credential, the same fail-closed fallback `active_provider()`
    itself takes for an un-opted-in mock, and the one provider under which
    `POST /api/auth/setup` creates nobody.
    """
    try:
        return active_provider().name
    except Exception:  # noqa: BLE001 — see docstring; the login page must render
        log.warning("could not read the auth provider; reporting 'local'")
        return "local"


def _setup_is_open(provider_name: str) -> bool:
    """Whether first-run setup is still a thing that can happen.

    Two conditions, and the second is permanent. Only `mock` has a first run
    to offer at all: `oidc` gets its first admin from
    `BOOTSTRAP_ADMIN_EMAIL` matching a real federated identity, and `local`
    from the desktop app's own /setup screen. And any user row at all closes
    it — not any *admin* row. "No admins yet" on a populated install would
    leave a standing endpoint that mints one.
    """
    if provider_name != "mock":
        return False
    with SessionLocal() as session:
        return not local_auth.users_exist(session)


@router.get("/provider", response_model=ProviderInfo)
def provider_info() -> ProviderInfo:
    """Name the door. A demo that cannot say which provider it is running is
    a demo that can silently exercise a different path from what ships."""
    name = _provider_name()
    return ProviderInfo(provider=name, setup_required=_setup_is_open(name))


class SetupRequest(BaseModel):
    """The first admin, as the person setting up a demo describes them.

    No password policy: this is a credential in a demo directory that exists
    only where `MOCK_IDP_ENABLED` was deliberately set. `auth.local`'s
    minimum lengths guard the desktop app's single real credential and stay
    there.
    """

    email: str = Field(min_length=3)
    password: str = Field(min_length=1)
    display_name: str | None = None


def _admin_groups() -> list[str]:
    """The directory groups this institution's map treats as IRB admin.

    Seeded onto the first admin's directory entry so that their claims say
    what their app row already says. Without it the mapping would be silent
    for them and the two halves would drift apart on the first login — the
    role would survive (`grant_module_role` is an upsert and an empty map
    revokes nothing), but the directory would be describing a different
    person from the one the app knows.
    """
    from settings.store import SettingsGroup, get_group

    target = f"{Module.IRB_REVIEW.value}:{ModuleRole.ADMIN.value}"
    try:
        table = get_group(SettingsGroup.AUTH).group_map
    except Exception:  # noqa: BLE001 — an unreadable map costs a seeded group, not setup
        return []
    return [group for group, mapped in table.items() if mapped == target]


#: Serializes the claim below. The re-check is a plain SELECT with no unique
#: constraint behind it, so on Postgres two racers in READ COMMITTED can both
#: see an empty users table and both insert. This closes that for the only
#: configuration in which the endpoint exists at all: `mock` requires
#: `MOCK_IDP_ENABLED`, which is a single-process demo, never a multi-worker
#: deployment. It is NOT a substitute for a database constraint — the honest
#: fix is a unique index guaranteeing at most one setup-created admin, and
#: that needs a migration. Recorded for the final review rather than smuggled
#: in here.
_SETUP_LOCK = threading.Lock()


def _existing_directory_subject(email: str) -> str | None:
    """The directory's subject id for this address, or None. Reads only.

    Setup is only reachable while the app has no users at all, so a directory
    entry that already exists here is the debris of a half-finished setup, and
    the retry that finds it should complete on the same subject id rather than
    dead-end on `idp_users.email`'s unique constraint. The password is never
    rewritten: a directory credential a second unauthenticated POST could
    change would be a password-reset endpoint nobody asked for.
    """
    from mockidp.db import find_idp_user

    existing = find_idp_user(email)
    return None if existing is None else existing.subject_id


def _claim_first_admin(body: SetupRequest, provider_name: str) -> None:
    """Take the one first-admin slot, or 404 having changed nothing.

    Ordering is load-bearing. The directory row is written **after** the app
    row is claimed and **before** that claim commits:

    - A racer who loses the re-check raises out before the directory write, so
      it leaves no `idp_users` account behind. That matters far beyond the
      instant of the race: an orphan directory row carrying admin groups
      outlives setup closing, and the person holding it would later sign in
      through the mock IdP, be mapped to admin by `map_groups`, and be
      provisioned as an administrator of an install whose setup shut long ago.
      A transient race must not mint a durable administrator.
    - If the directory write itself fails, the app transaction never commits,
      so setup stays open and the operator can simply try again.

    The remaining window — directory row written, `commit()` then fails — is
    self-healing: setup is still open and the retry reuses that subject id.
    """
    from mockidp.db import create_idp_user

    reused = _existing_directory_subject(body.email)
    subject_id = reused or f"mock:{uuid4().hex}"

    with SessionLocal() as session:
        # Re-asked inside the session that writes, under _SETUP_LOCK: two
        # setup POSTs racing on a fresh install must not both mint an admin.
        if local_auth.users_exist(session):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
        user = User(
            subject_id=subject_id,
            email=body.email,
            display_name=body.display_name,
            institution=_institution_from(body.email),
            role=UserRole.ADMIN,
        )
        session.add(user)
        session.flush()
        # `user_module_roles` is what the request-layer gates actually read.
        # Only irb_review is granted: which modules an install RUNS is
        # `module_entitlements`' question, answered below by
        # `ensure_first_run_entitlement`, and a role may be held in a module
        # that is switched off. So the module half of first run is admin of
        # the one module, and the entitlement half is switching it on.
        grant_module_role(
            user.id,
            Module.IRB_REVIEW,
            ModuleRole.ADMIN,
            session=session,
            source="setup",
        )
        # The install-wide half, and the reason it is a separate call: system
        # admin is granted, never derived from module roles. First run is
        # where system admin #1 comes from; after this, only an existing
        # system admin can make another.
        grant_system_admin(user.id, session=session, source="setup")
        record_event(
            event_type="auth.setup_admin_created",
            user_id=user.id,
            payload={
                "email": body.email,
                "subject_id": subject_id,
                "provider": provider_name,
            },
            session=session,
        )
        if reused is None:
            create_idp_user(
                subject_id=subject_id,
                email=body.email,
                password=body.password,
                display_name=body.display_name,
                groups=_admin_groups(),
            )
        session.commit()
        admin_id = user.id

    # Outside the transaction above, on purpose: `activate` opens its own
    # session and writes an audit row with a real FK to `users.id`, so the
    # administrator has to be committed before the entitlement can name them.
    # Absence of a row means OFF and `app.py` mounts only what is on, so
    # without this a fresh federated install has an administrator and nothing
    # to administer.
    from modules.activation import ensure_first_run_entitlement

    ensure_first_run_entitlement(admin_id)


@router.post("/setup", status_code=status.HTTP_201_CREATED)
def setup(body: SetupRequest) -> dict:
    """Create the first admin twice over, then get out of the way for good.

    Twice over on purpose: an `idp_users` row in the mock directory AND a
    `users` row in the app, sharing one subject id. The app row is what
    carries `irb_review:admin`; the directory row is what lets that person
    sign in. So even the first admin walks the real OIDC dance from their very
    first login, and the demo rehearses the flow that ships instead of a
    shortcut around it.

    **404, not 403, once any user exists** — and 404 forever after. A standing
    admin-creation endpoint on a deployed system is a way in, and 403 would
    still confirm the endpoint is there to be found.
    """
    name = _provider_name()
    if not _setup_is_open(name):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    with _SETUP_LOCK:
        _claim_first_admin(body, name)
    return {"ok": True}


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
        local_auth.set_session_cookie(response, token)
        return to_auth_user(user)


class SessionRenewal(BaseModel):
    """When the caller's session now expires, and whether this call moved it.

    `renewed` is False for a session that was not yet close enough to expiry
    to be worth a write — a real answer, not a failure, which is why it is a
    field rather than a status code.
    """

    expires_at: datetime
    renewed: bool


@router.post("/session/renew", response_model=SessionRenewal)
def renew_session(
    current_user: Annotated[AuthUser, Depends(get_current_user)],
    response: Response,
    irb_session: Annotated[str | None, Cookie()] = None,
) -> SessionRenewal:
    """Extend the session the caller is already signed in with.

    Three properties, and each is one of the things the old callback-shaped
    renewal did not have:

    - **It is authenticated.** `get_current_user` runs first, so an anonymous
      caller never reaches the row.
    - **It extends, it does not resurrect.** `local_auth.renew_session`
      re-checks `revoked_at` and `expires_at` under `live_session`, the same
      definition the request-time lookup uses. A revoked or expired session
      answers 401 and stays dead — logout has to mean logout, and a 30-day
      expiry has to actually arrive for someone who stops using the app.
    - **It has a threshold.** `SESSION_RENEW_WITHIN` (7 of the 30 days) means
      the row and the audit event are written at most once every 23 days of
      continuous use, not once per call.

    The extension and the event that records it commit together, in one
    transaction: `local_auth.renew_session` flushes the new `expires_at` and
    leaves the commit here, after `record_event` has queued its row. It used
    to commit inside `renew_session`, which meant a failed audit write left a
    session extended by 30 days with nothing in the trail saying so — an
    unaudited renewal being precisely the thing this route exists to make
    impossible.

    Requires the cookie specifically. A bearer-token client holds no
    `user_sessions` row at all — its lifetime is its IdP's to manage, not
    this application's — so there is nothing here for it to renew, and 400
    says that rather than pretending to succeed.
    """
    if not irb_session:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "No session cookie to renew. Bearer-token clients have no "
                "server-side session; their token's lifetime is the identity "
                "provider's."
            ),
        )
    with SessionLocal() as session:
        result = local_auth.renew_session(irb_session, session)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session expired or revoked",
            )
        row, renewed = result
        expires_at, session_id = row.expires_at, row.id
        if renewed:
            record_event(
                event_type="auth.session_renewed",
                user_id=current_user.id,
                user_id_fk=current_user.id,
                payload={
                    "session_id": session_id,
                    "expires_at": expires_at.isoformat(),
                },
                session=session,
            )
            session.commit()

    if renewed:
        # The cookie carries its own lifetime, so sliding the row without
        # re-sending `max_age` would leave the browser discarding a session
        # the server still honours.
        local_auth.set_session_cookie(response, irb_session)
    return SessionRenewal(expires_at=expires_at, renewed=renewed)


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
