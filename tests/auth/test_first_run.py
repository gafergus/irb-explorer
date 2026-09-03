"""First run differs by provider, and then disappears for good.

`/api/auth/provider` is the one thing the login page asks: which door is this,
and is there still a first-run door at all. Both answers come from live state,
so a demo cannot silently exercise a different path from what ships.
"""

from urllib.parse import parse_qs, urlparse

import pytest


def _sign_in(client, email: str, password: str) -> None:
    """Walk the whole OIDC dance the browser walks."""
    start = client.get("/api/auth/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    posted = client.post(
        "/mock-idp/authorize",
        data={"username": email, "password": password, "state": state},
        follow_redirects=False,
    )
    code = parse_qs(urlparse(posted.headers["location"]).query)["code"][0]
    done = client.get(
        f"/api/auth/callback?code={code}&state={state}", follow_redirects=False
    )
    assert done.status_code in (302, 307), done.text


def test_setup_creates_the_first_admin_in_both_places(mock_idp_client):
    """Under `mock`, the first admin exists twice: an idp_users row in the
    directory and a users row in the app. Even the first admin then signs in
    through the OIDC dance, so the demo rehearses the real flow from the very
    first login."""
    from mockidp.db import find_idp_user

    resp = mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "boss@uni.test", "password": "pw", "display_name": "Boss"},
    )
    assert resp.status_code == 201, resp.text
    assert find_idp_user("boss@uni.test") is not None

    me = mock_idp_client.get("/api/auth/provider").json()
    assert me["setup_required"] is False


def test_setup_404s_once_an_admin_exists(mock_idp_client):
    """Permanently. A live setup endpoint on a deployed system is a way in."""
    mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "boss2@uni.test", "password": "pw", "display_name": "B"},
    )
    second = mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "sneak@uni.test", "password": "pw", "display_name": "S"},
    )
    assert second.status_code == 404


def test_the_first_admin_is_admin_of_every_installed_module(mock_idp_client):
    from auth.roles import Module, ModuleRole, roles_for
    from db.models import User
    from db.session import SessionLocal

    mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "boss3@uni.test", "password": "pw", "display_name": "B"},
    )
    with SessionLocal() as s:
        uid = s.query(User).filter_by(email="boss3@uni.test").one().id
    assert roles_for(uid)[Module.IRB_REVIEW] is ModuleRole.ADMIN


def test_the_first_admin_signs_in_through_the_real_dance(mock_idp_client):
    """The directory credential setup created is the one that works at the
    IdP, and the app row it created is the one the session lands on -- the
    two are the same person because they share a subject id."""
    mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "boss4@uni.test", "password": "pw", "display_name": "B"},
    )
    _sign_in(mock_idp_client, "boss4@uni.test", "pw")

    me = mock_idp_client.get("/api/auth/me")
    assert me.status_code == 200, me.text
    assert me.json()["email"] == "boss4@uni.test"
    assert me.json()["module_roles"] == {"irb_review": "admin"}

    from db.models import User
    from db.session import SessionLocal

    with SessionLocal() as s:
        assert s.query(User).filter_by(email="boss4@uni.test").count() == 1


def test_a_provider_session_authenticates_whatever_auth_mode_says(
    mock_idp_client, monkeypatch
):
    """The reconciliation, pinned.

    `AuthSettings.provider` decides how identity arrives; AUTH_MODE does not
    get a second vote. Before this, a callback under AUTH_MODE=oidc completed
    the whole dance and then 401'd every subsequent request, because
    `get_current_user` only consulted the cookie in local mode.
    """
    from mockidp.db import create_idp_user

    monkeypatch.setenv("AUTH_MODE", "oidc")
    create_idp_user(
        subject_id="s-mode",
        email="mode@uni.test",
        password="pw",
        groups=["irb-analysts"],
    )
    _sign_in(mock_idp_client, "mode@uni.test", "pw")
    assert mock_idp_client.get("/api/auth/me").status_code == 200


def test_under_oidc_setup_creates_nobody(oidc_client):
    """Reuses BOOTSTRAP_ADMIN_EMAIL: the first federated identity matching
    that address is granted admin. Creating a local account under `oidc` would
    be a second way in that the institution's IdP does not know about."""
    assert oidc_client.post(
        "/api/auth/setup",
        json={"email": "x@uni.test", "password": "pw", "display_name": "X"},
    ).status_code == 404


def test_the_login_page_names_the_active_provider(mock_idp_client):
    """So a demo cannot silently exercise a different path from what ships."""
    assert mock_idp_client.get("/api/auth/provider").json()["provider"] == "mock"


def test_the_login_page_says_setup_is_open_on_a_fresh_mock_install(mock_idp_client):
    body = mock_idp_client.get("/api/auth/provider").json()
    assert body["provider"] == "mock"
    assert body["setup_required"] is True


def test_oidc_never_offers_setup(oidc_client):
    """There is nothing to set up: the institution's directory already knows
    who everyone is."""
    body = oidc_client.get("/api/auth/provider").json()
    assert body["provider"] == "oidc"
    assert body["setup_required"] is False
