"""A real redirect/code/token/claims round trip, in process.

A mock that skips the dance rehearses nothing -- the failure modes worth
finding before a customer's IdP are exactly the ones a shortcut removes. In
process means no network, so it still works on a client's guest wifi.
"""

from urllib.parse import parse_qs, urlparse

import pytest

from mockidp.db import create_idp_user, idp_db_path


def test_the_idp_has_its_own_database(tmp_path, monkeypatch):
    """Separate from the app DB on purpose.

    You can add a user to "the directory" without touching app data, and the
    app learns about them only through claims -- which is how the real
    integration will behave.
    """
    import db.models

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert idp_db_path().name == "mock-idp.db"
    assert idp_db_path().parent == tmp_path
    # The path is only half of it. `IdpUser` on `db.models.Base` would put the
    # directory in the app's metadata, alembic would want to manage it, and
    # the separation would be a fiction the file name still agreed with.
    assert "idp_users" not in db.models.Base.metadata.tables


def test_a_full_round_trip_yields_claims(mock_idp_client):
    create_idp_user(
        subject_id="s-1",
        email="analyst@uni.test",
        display_name="A Analyst",
        password="pw",
        groups=["irb-analysts"],
    )

    start = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    assert start.status_code == 307
    authorize = urlparse(start.headers["location"])
    assert authorize.path == "/mock-idp/authorize"
    state = parse_qs(authorize.query)["state"][0]

    posted = mock_idp_client.post(
        "/mock-idp/authorize",
        data={"username": "analyst@uni.test", "password": "pw", "state": state},
        follow_redirects=False,
    )
    callback = urlparse(posted.headers["location"])
    code = parse_qs(callback.query)["code"][0]

    done = mock_idp_client.get(
        f"/api/auth/callback?code={code}&state={state}", follow_redirects=False
    )
    assert done.status_code in (302, 307)

    me = mock_idp_client.get("/api/auth/me").json()
    assert me["email"] == "analyst@uni.test"
    assert me["module_roles"] == {"irb_review": "analyst"}


def test_a_bad_password_yields_no_code(mock_idp_client):
    create_idp_user(
        subject_id="s-2", email="x@uni.test", password="right", groups=[]
    )
    start = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    resp = mock_idp_client.post(
        "/mock-idp/authorize",
        data={"username": "x@uni.test", "password": "wrong", "state": state},
        follow_redirects=False,
    )
    assert resp.status_code == 401


def test_a_code_cannot_be_replayed(mock_idp_client):
    """One-time codes are part of the dance worth rehearsing."""
    create_idp_user(
        subject_id="s-3", email="r@uni.test", password="pw", groups=["irb-admins"]
    )
    start = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    posted = mock_idp_client.post(
        "/mock-idp/authorize",
        data={"username": "r@uni.test", "password": "pw", "state": state},
        follow_redirects=False,
    )
    code = parse_qs(urlparse(posted.headers["location"]).query)["code"][0]
    assert mock_idp_client.get(
        f"/api/auth/callback?code={code}&state={state}", follow_redirects=False
    ).status_code in (302, 307)
    second = mock_idp_client.get(
        f"/api/auth/callback?code={code}&state={state}", follow_redirects=False
    )
    assert second.status_code == 401


def test_a_mismatched_state_is_refused(mock_idp_client):
    """A VALID, unspent code, presented against a state the browser no longer
    holds -- which is code injection, the attack `state` exists to stop.

    A callback carrying `code=whatever` proves nothing: it 401s on the code
    lookup whether or not anyone checks `state`. So this starts a first login
    (state A), mints a real code under it, then starts a second login, which
    overwrites the cookie with state B. The `(code, state A)` pair is still
    perfectly redeemable at the token endpoint; the only thing that refuses it
    is the app comparing state A against the cookie. Delete that comparison
    and this test fails.
    """
    create_idp_user(subject_id="s-4", email="s@uni.test", password="pw", groups=[])

    first = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    state_a = parse_qs(urlparse(first.headers["location"]).query)["state"][0]
    posted = mock_idp_client.post(
        "/mock-idp/authorize",
        data={"username": "s@uni.test", "password": "pw", "state": state_a},
        follow_redirects=False,
    )
    code = parse_qs(urlparse(posted.headers["location"]).query)["code"][0]

    second = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    state_b = parse_qs(urlparse(second.headers["location"]).query)["state"][0]
    assert state_b != state_a

    resp = mock_idp_client.get(
        f"/api/auth/callback?code={code}&state={state_a}", follow_redirects=False
    )
    assert resp.status_code == 401
    assert mock_idp_client.get("/api/auth/me").status_code == 401


def test_the_idp_is_absent_unless_it_is_the_provider(settings_store, tmp_path, monkeypatch):
    """Directory-minting endpoints with no auth in front of them are a hole
    in any deployment that did not ask for a mock."""
    from fastapi.testclient import TestClient

    from app import create_app

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MOCK_IDP_ENABLED", "true")
    settings_store.put_auth_provider("oidc")
    client = TestClient(create_app())
    assert client.get("/mock-idp/authorize").status_code == 404
    assert client.post(
        "/mock-idp/authorize", data={"username": "a", "password": "b", "state": "s"}
    ).status_code == 404


@pytest.mark.parametrize(
    "hostile",
    [
        "https://evil.test/steal",
        "//evil.test/steal",
        "http://localhost:8000/api/auth/callback",
        "/\\evil.test",
    ],
)
def test_an_off_origin_redirect_uri_is_refused(mock_idp_client, hostile):
    """An unvalidated `redirect_uri` hands the authorization code to whoever
    named it, from our own origin. Refused before a code exists, so a rejected
    request never has one in flight -- and refused with 400, never a redirect,
    since redirecting is the thing being abused."""
    create_idp_user(subject_id="s-5", email="v@uni.test", password="pw", groups=[])
    start = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]

    posted = mock_idp_client.post(
        "/mock-idp/authorize",
        data={
            "username": "v@uni.test",
            "password": "pw",
            "state": state,
            "redirect_uri": hostile,
        },
        follow_redirects=False,
    )
    assert posted.status_code == 400
    assert "location" not in posted.headers

    form = mock_idp_client.get(f"/mock-idp/authorize?state={state}&redirect_uri={hostile}")
    assert form.status_code == 400


def test_without_the_env_opt_in_there_is_no_mock_idp(settings_store, tmp_path, monkeypatch):
    """`AuthSettings.provider` defaults to "mock", so "nobody configured
    anything" must not be a way into a demo IdP that mints its own users.
    Without MOCK_IDP_ENABLED the provider is `local` and the router is absent.
    """
    from fastapi.testclient import TestClient

    from app import create_app
    from auth.providers import active_provider

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    # Explicitly false rather than delenv: pydantic-settings also reads the
    # developer's own `.env`, which `delenv` cannot reach, and process env
    # outranks it. This asserts "the flag is not on", deterministically.
    monkeypatch.setenv("MOCK_IDP_ENABLED", "false")
    settings_store.put_auth_provider("mock")

    assert active_provider().name == "local"
    client = TestClient(create_app())
    assert client.get("/mock-idp/authorize").status_code == 404
    assert client.post(
        "/mock-idp/authorize", data={"username": "a", "password": "b", "state": "s"}
    ).status_code == 404
