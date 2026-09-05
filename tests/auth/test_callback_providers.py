"""`GET /api/auth/callback` is unauthenticated and provider-agnostic.

Which means it does three different things, and only one of them was ever
covered: `tests/mockidp/test_oidc_roundtrip.py` exercises it under `mock` and
nothing exercised it under `local` or `oidc`. A route that behaves according
to a setting, tested under one value of that setting, is tested nowhere.

This file covers the other two, and the shared-group-map fix that came out of
looking at them: under `oidc` the callback was the ONLY place `map_groups`
was applied, so a bearer client that never walked it kept whatever role it
was first given no matter what the institution's directory said.

The signing harness lives in `tests/auth/conftest.py` — one definition of "a
valid token for this install", shared with `test_dependency.py`, so a change
to the validator cannot leave two test files disagreeing about what one is.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import create_app
from auth import local as local_auth
from auth.roles import Module, ModuleRole, roles_for
from db.models import User
from db.session import SessionLocal
from tests.auth.conftest import make_token

# --- local: there is no round trip to finish ---------------------------------


@pytest.fixture
def local_client(tmp_path, monkeypatch, settings_store):
    """A TestClient on the provider an unconfigured install actually runs.

    `local` is `active_provider()`'s fail-closed fallback, so this is not an
    exotic configuration — it is the default one.
    """
    settings_store.put_auth_provider("local")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "True")
    return TestClient(create_app())


def _signed_in_local_user(client: TestClient) -> tuple[str, str]:
    """A real `users` row plus a live `irb_session` token for it, without
    going through a password: this file is about the callback, not about
    `auth.local.authenticate`."""
    with SessionLocal() as session:
        user = User(
            subject_id="local:someone",
            email="someone@uni.test",
            display_name="Someone",
            role="user",
        )
        session.add(user)
        session.flush()
        token = local_auth.create_session(user.id, session)
        session.commit()
        user_id = user.id
    client.cookies.set(local_auth.SESSION_COOKIE_NAME, token)
    return user_id, token


def test_the_callback_refuses_under_local_rather_than_renewing_a_session(
    local_client,
):
    """The defect this covers: `LocalProvider.complete_login` used to read
    the caller's own `irb_session` cookie and hand it back as an identity,
    and the callback then minted a FRESH session from it — on an
    unauthenticated route. A signed-in local user could therefore renew
    indefinitely and never re-enter their password, which is the one thing
    `SESSION_TTL` exists to prevent.

    Mutation: restore `LocalProvider.complete_login`'s cookie read. The
    status becomes 302 and the cookie assertion below fails.
    """
    _signed_in_local_user(local_client)
    resp = local_client.get("/api/auth/callback", follow_redirects=False)
    assert resp.status_code == 501
    # Not merely "not 302": the point is that no NEW session was handed out.
    assert local_auth.SESSION_COOKIE_NAME not in resp.cookies
    # And the operator is told which door does work, rather than getting a
    # bare status code on the login page of a fresh install.
    assert "/api/auth/local/login" in resp.json()["detail"]


def test_the_local_callback_mints_no_session_row_at_all(local_client):
    """The cookie header is the symptom; the `user_sessions` row is the fact.

    A 501 that still wrote a row would leave a live credential behind that
    the response merely failed to mention.
    """
    from db.models import UserSession

    _signed_in_local_user(local_client)
    with SessionLocal() as session:
        before = session.query(UserSession).count()
    local_client.get("/api/auth/callback", follow_redirects=False)
    with SessionLocal() as session:
        assert session.query(UserSession).count() == before


def test_the_existing_local_session_still_works_after_the_refusal(local_client):
    """Refusing to renew must not revoke. The cookie the caller already holds
    is a valid credential until it expires; the callback simply is not how it
    gets extended."""
    _signed_in_local_user(local_client)
    assert local_client.get("/api/auth/callback").status_code == 501
    assert local_client.get("/api/auth/me").status_code == 200


def test_the_local_callback_cannot_re_trigger_bootstrap_promotion(
    local_client, monkeypatch
):
    """`maybe_grant_bootstrap_admin` ran on every callback. On an install
    with no admin yet, that made an unauthenticated GET a promotion trigger
    for whoever matched `BOOTSTRAP_ADMIN_EMAIL`. Bootstrap belongs on an
    actual sign-in, not on a route anyone can hit repeatedly.

    Mutation: restore `LocalProvider.complete_login`. `roles_for` then
    reports `irb_review:admin` and this fails.
    """
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "someone@uni.test")
    user_id, _ = _signed_in_local_user(local_client)
    assert roles_for(user_id) == {}

    local_client.get("/api/auth/callback", follow_redirects=False)
    assert roles_for(user_id) == {}


# --- oidc: a valid token IS a completed login --------------------------------


@pytest.fixture
def oidc_bearer_client(tmp_path, monkeypatch, settings_store, configured_oidc):
    """`oidc`, with the issuer/client-id `validate_token` needs.

    `configured_oidc` writes those two fields; `put_auth_provider` then flips
    `provider` on the same settings row without disturbing them.
    """
    settings_store.put_auth_provider("oidc")
    settings_store.put_auth_group_map(
        {"irb-analysts": "irb_review:analyst", "irb-admins": "irb_review:admin"}
    )
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "True")
    return TestClient(create_app())


def _user_id_for(subject_id: str) -> str:
    with SessionLocal() as session:
        row = session.query(User).filter(User.subject_id == subject_id).one()
        return row.id


def test_the_oidc_callback_exchanges_a_valid_token_for_a_session(
    oidc_bearer_client, patch_jwks, signing_key
):
    """Legitimate, and now covered: the token proves the identity as
    completely as an authorization code does, so exchanging it for a browser
    session is the honest thing for a bearer-only integration to offer.

    Mutation: make `OIDCProvider.complete_login` raise `NotImplementedError`
    like its `begin_login` does — this becomes a 501.
    """
    token = make_token(signing_key, sub="oidc:alice", email="alice@uni.test")
    resp = oidc_bearer_client.get(
        "/api/auth/callback",
        headers={"Authorization": f"Bearer {token}"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.cookies.get(local_auth.SESSION_COOKIE_NAME)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": "Basic abc"},
    ],
    ids=["no-header", "garbage-token", "wrong-scheme"],
)
def test_the_oidc_callback_mints_nothing_without_a_valid_token(
    oidc_bearer_client, patch_jwks, headers
):
    """The other half of the exchange. Without this, a `complete_login` that
    returned a hardcoded identity would pass the test above."""
    resp = oidc_bearer_client.get(
        "/api/auth/callback", headers=headers, follow_redirects=False
    )
    assert resp.status_code == 401
    assert local_auth.SESSION_COOKIE_NAME not in resp.cookies


def test_an_expired_token_is_not_laundered_into_a_fresh_session(
    oidc_bearer_client, patch_jwks, signing_key
):
    """The exchange must not outlive what it is exchanging. An expired token
    turning into a 12-hour cookie would make the IdP's expiry advisory."""
    token = make_token(signing_key, sub="oidc:stale", expired=True)
    resp = oidc_bearer_client.get(
        "/api/auth/callback",
        headers={"Authorization": f"Bearer {token}"},
        follow_redirects=False,
    )
    assert resp.status_code == 401


# --- one group map, both doors ------------------------------------------------
#
# `auth.dependency._get_or_create_user` (bearer) did not apply `map_groups`;
# `api.auth._provision_from_identity` (callback) did. design.md §16.5 says a
# federated login is a second way to change someone's role — true only for
# `mock` until 2026-09-04.
#
# Mutation for this whole block: delete the `apply_group_map(...)` call from
# `_get_or_create_user`. Every test below fails; nothing else in the suite
# does, which is exactly why they are here.


def test_a_bearer_login_applies_the_directory_group_map(
    oidc_bearer_client, patch_jwks, signing_key
):
    token = make_token(
        signing_key, sub="oidc:bob", email="bob@uni.test", groups=["irb-analysts"]
    )
    assert (
        oidc_bearer_client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        ).status_code
        == 200
    )
    assert roles_for(_user_id_for("oidc:bob")) == {
        Module.IRB_REVIEW: ModuleRole.ANALYST
    }


def test_a_directory_group_change_reaches_a_client_that_never_walks_the_callback(
    oidc_bearer_client, patch_jwks, signing_key
):
    """The claim design.md §16.5 makes, tested on the door it was false for.

    Present as an analyst, then present again as an admin — no callback, no
    cookie, just the header a bearer client sends on every request.
    """
    headers = lambda groups: {  # noqa: E731 — one expression, read once
        "Authorization": "Bearer "
        + make_token(
            signing_key, sub="oidc:carol", email="carol@uni.test", groups=groups
        )
    }
    oidc_bearer_client.get("/api/auth/me", headers=headers(["irb-analysts"]))
    user_id = _user_id_for("oidc:carol")
    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ANALYST}

    oidc_bearer_client.get("/api/auth/me", headers=headers(["irb-admins"]))
    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}


@pytest.mark.parametrize("groups", [None, []], ids=["claim-absent", "claim-empty"])
def test_a_bearer_login_with_no_groups_revokes_nothing(
    oidc_bearer_client, patch_jwks, signing_key, groups
):
    """An empty map means "these claims say nothing about roles", never
    "this person has no roles" — the same rule the callback path already
    followed. Both shapes an IdP can send are covered, because "no `groups`
    key" and "`groups: []`" reach `map_groups` as the same `[]` only because
    `_get_or_create_user` normalises them, and that normalisation is the kind
    of line a refactor drops.

    Without this, "apply the map" could reasonably have been implemented as
    "make the roles equal the map", which would strip the module role off
    every desktop and bootstrap admin whose IdP sends no groups.
    """
    from auth.roles import grant_module_role

    token = make_token(
        signing_key, sub="oidc:dave", email="dave@uni.test", groups=groups
    )
    oidc_bearer_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    user_id = _user_id_for("oidc:dave")

    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session
        )
        session.commit()

    oidc_bearer_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}


def test_a_group_map_demotion_of_the_last_admin_is_refused_not_applied(
    oidc_bearer_client, patch_jwks, signing_key
):
    """The bearer path inherits the last-administrator invariant, because it
    now calls the same function. `LastAdminError` is caught inside
    `apply_group_map`, so the sign-in still succeeds — a directory edit must
    not fail someone's login, only fail to demote them.

    Mutation: let `apply_group_map` propagate `LastAdminError` instead of
    logging it. `/api/auth/me` becomes a 500 and this fails on the status.
    """
    from auth.roles import grant_module_role

    admin_token = make_token(
        signing_key, sub="oidc:erin", email="erin@uni.test", groups=["irb-admins"]
    )
    oidc_bearer_client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {admin_token}"}
    )
    user_id = _user_id_for("oidc:erin")
    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session
        )
        session.commit()
    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}

    demoted = make_token(
        signing_key, sub="oidc:erin", email="erin@uni.test", groups=["irb-analysts"]
    )
    resp = oidc_bearer_client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {demoted}"}
    )
    assert resp.status_code == 200
    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}


# --- the refusal is recorded when it is news, not once per request -----------
#
# Applying the group map on the bearer path made `_refuse_if_last_admin` a
# PER-REQUEST code path. Before that it ran once per callback login. One wrong
# `group_map` entry — a directory that calls a module's last administrator an
# analyst — therefore wrote an `auth.module_role_lockout_refused` row on every
# request that person made, forever: unbounded audit growth, and every row
# contending on the single `audit_chain_head` row that gives the hash chain
# its total order.


def _refusals(user_id: str) -> list:
    import sqlalchemy as sa

    from db.models import AuditEvent

    with SessionLocal() as session:
        return list(
            session.scalars(
                sa.select(AuditEvent)
                .where(
                    AuditEvent.event_type == "auth.module_role_lockout_refused"
                )
                .where(AuditEvent.user_id == user_id)
                .order_by(AuditEvent.seq)
            ).all()
        )


def _as_last_admin(client, signing_key, *, sub: str, email: str) -> str:
    """Sign someone in as `irb-admins`, then make them the ONLY admin."""
    from auth.roles import grant_module_role

    token = make_token(signing_key, sub=sub, email=email, groups=["irb-admins"])
    client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    user_id = _user_id_for(sub)
    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session
        )
        session.commit()
    return user_id


def test_a_standing_group_map_misconfiguration_does_not_audit_once_per_request(
    oidc_bearer_client, patch_jwks, signing_key
):
    """N requests, one event.

    The directory keeps saying "analyst" about the only administrator, and the
    answer keeps being no. That is one fact about the install's configuration,
    not one fact per HTTP request, and the audit trail records it once.

    Mutation: make `auth.roles._refusal_is_news` return True unconditionally
    (or empty `_AUTOMATIC_SOURCES`). This sees 6 events instead of 1.
    """
    user_id = _as_last_admin(
        oidc_bearer_client, signing_key, sub="oidc:flo", email="flo@uni.test"
    )
    demoted = make_token(
        signing_key, sub="oidc:flo", email="flo@uni.test", groups=["irb-analysts"]
    )
    for _ in range(6):
        resp = oidc_bearer_client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {demoted}"}
        )
        assert resp.status_code == 200

    assert len(_refusals(user_id)) == 1, (
        "one standing misconfiguration, one audit row"
    )
    # And the guard still guards: suppressing the EVENT must not suppress the
    # REFUSAL. Without this, "record nothing" would pass the count above while
    # letting the directory demote the last admin.
    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ADMIN}


def test_the_first_refusal_is_still_recorded(
    oidc_bearer_client, patch_jwks, signing_key
):
    """The half a deduplication test can silently lose.

    Mutation: drop the `record_event` call from `_refuse_if_last_admin`
    entirely, or add `"idp"`-shaped blanket suppression. The test above still
    passes at 0 events; this one fails.
    """
    user_id = _as_last_admin(
        oidc_bearer_client, signing_key, sub="oidc:gus", email="gus@uni.test"
    )
    demoted = make_token(
        signing_key, sub="oidc:gus", email="gus@uni.test", groups=["irb-analysts"]
    )
    oidc_bearer_client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {demoted}"}
    )
    events = _refusals(user_id)
    assert len(events) == 1
    assert events[0].payload == {
        "module": "irb_review",
        "role": "admin",
        "source": "idp",
        "attempted": "grant",
    }


def test_a_deliberate_admin_attempt_is_recorded_every_single_time(
    oidc_bearer_client, patch_jwks, signing_key
):
    """Deduplication is for the source with nobody behind it, and ONLY that.

    An administrator who tries to demote the last admin twice was refused
    twice, and "how many times did somebody try" is the question a security
    reviewer asks of this event. A suppression widened to cover `admin` would
    erase exactly that.

    Mutation: add `"admin"` to `auth.roles._AUTOMATIC_SOURCES`. This sees 1
    event instead of 3.
    """
    from auth.roles import LastAdminError, grant_module_role

    user_id = _as_last_admin(
        oidc_bearer_client, signing_key, sub="oidc:hal", email="hal@uni.test"
    )
    for _ in range(3):
        with SessionLocal() as session:
            with pytest.raises(LastAdminError):
                grant_module_role(
                    user_id,
                    Module.IRB_REVIEW,
                    ModuleRole.ANALYST,
                    session=session,
                    source="admin",
                )
            session.commit()  # the refusal's own event, as the API does

    assert len(_refusals(user_id)) == 3


def test_a_real_role_change_makes_the_next_refusal_news_again(
    oidc_bearer_client, patch_jwks, signing_key
):
    """Suppression is "nothing has changed since", not "ever recorded".

    A second administrator arrives (so the demotion goes through), then leaves
    again (so the person is once more the last admin) — and the refusal that
    follows is a NEW fact about a new state, recorded rather than swallowed by
    a row from before any of it happened.

    Mutation: make `_refusal_is_news` look only at prior
    `auth.module_role_lockout_refused` events instead of at the latest
    `auth.module_role_*` event. This sees 1 event instead of 2.
    """
    from auth.roles import grant_module_role, revoke_module_role

    user_id = _as_last_admin(
        oidc_bearer_client, signing_key, sub="oidc:ivy", email="ivy@uni.test"
    )
    demoted = make_token(
        signing_key, sub="oidc:ivy", email="ivy@uni.test", groups=["irb-analysts"]
    )
    oidc_bearer_client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {demoted}"}
    )
    assert len(_refusals(user_id)) == 1

    # A colleague becomes an admin, so the map's demotion is now allowed and
    # actually lands...
    admin_token = make_token(
        signing_key, sub="oidc:jax", email="jax@uni.test", groups=["irb-admins"]
    )
    oidc_bearer_client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {admin_token}"}
    )
    oidc_bearer_client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {demoted}"}
    )
    assert roles_for(user_id) == {Module.IRB_REVIEW: ModuleRole.ANALYST}

    # ...then ivy is made the last admin all over again.
    with SessionLocal() as session:
        grant_module_role(
            user_id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session
        )
        revoke_module_role(_user_id_for("oidc:jax"), Module.IRB_REVIEW, session=session)
        session.commit()

    oidc_bearer_client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {demoted}"}
    )
    assert len(_refusals(user_id)) == 2
