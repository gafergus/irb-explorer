"""The flags on `irb_session`, and the one place they are set.

The cookie IS the session — `auth/local.py::get_user_by_session_token` looks a
`user_sessions` row up by its hash and hands back the user. So a browser that
sends it over plain HTTP hands a network attacker thirty days as that person.
It went out without `Secure` on all three paths that set it (the federated
callback, local login, and renewal — which simply copied the first two) until
2026-09-04.

Two kinds of test here, because either alone leaves a real hole:

* **Behavioural** — the flag is present when TLS is in front of the process
  and absent when it provably is not. `Secure` on the desktop app, which
  serves itself over `http://127.0.0.1`, is not a hardening: the browser drops
  the cookie and nobody can sign in.
* **Structural** — the flag is decided in exactly one place. The reason it was
  missing everywhere is that it was missing from four longhand `set_cookie`
  calls, and there was no single site for it to be missing from. A test that
  only checked the two paths it could easily drive would have passed on the
  branch that shipped the bug.
"""

from __future__ import annotations

import ast
import pathlib

import pytest
from fastapi.testclient import TestClient

from app import create_app
from auth import local as local_auth
from db.session import SessionLocal

USERNAME = "cookieadmin"
PASSWORD = "s3cure-password"

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


@pytest.fixture
def login(tmp_path, monkeypatch, settings_store):
    """`(client, set_cookie_header)` from a real `POST /api/auth/local/login`.

    A genuine login rather than a hand-built header: the flags under test are
    the ones the app actually emits, and `response.set_cookie` is the only
    thing that can be got wrong here.
    """

    def _login(*, auth_mode: str | None, hostname: str) -> str:
        settings_store.put_auth_provider("local")
        monkeypatch.setenv("DATA_DIR", str(tmp_path))
        monkeypatch.setenv("AUTH_ENABLED", "True")
        monkeypatch.setenv("APP_HOSTNAME", hostname)
        if auth_mode is None:
            monkeypatch.delenv("AUTH_MODE", raising=False)
        else:
            monkeypatch.setenv("AUTH_MODE", auth_mode)
        client = TestClient(create_app())
        with SessionLocal() as session:
            local_auth.create_local_admin(USERNAME, PASSWORD, session)
        resp = client.post(
            "/api/auth/local/login", json={"username": USERNAME, "password": PASSWORD}
        )
        assert resp.status_code == 200, resp.text
        headers = [
            h
            for h in resp.headers.get_list("set-cookie")
            if h.startswith(f"{local_auth.SESSION_COOKIE_NAME}=")
        ]
        assert len(headers) == 1, headers
        return headers[0]

    return _login


def test_a_tls_deployment_gets_a_secure_session_cookie(login):
    """The fix. `app_hostname` is documented on `config.Settings` as the
    hostname Caddy terminates TLS on, so a deployment that set a real one has
    TLS and must not be handing its session cookie to plaintext HTTP.

    Mutation: drop `secure=` from `local_auth.set_session_cookie`, or hardcode
    it False. `HttpOnly` is asserted alongside so that deleting the whole
    keyword block would not pass either.
    """
    header = login(auth_mode=None, hostname="irb.example.edu")
    assert "Secure" in header
    assert "HttpOnly" in header


def test_the_desktop_app_does_not_get_a_secure_session_cookie(login):
    """The accommodation, and it is not a nicety: the packaged app serves
    itself over `http://127.0.0.1` on a private port, and WKWebView discards a
    `Secure` cookie set from that origin — sign-in simply stops working, with
    no error to explain it.

    Mutation: hardcode `secure=True` in `set_session_cookie`. This is the only
    test that fails, which is the point of having it.
    """
    header = login(auth_mode="local", hostname="localhost")
    assert "Secure" not in header


def test_an_unterminated_localhost_install_does_not_get_one_either(login):
    """`make dev` runs the real auth mode against `http://localhost:8000`.
    Deciding on `auth_mode` alone would mark that cookie `Secure` and break
    the mock-IdP demo the same way.

    Mutation: drop the `app_hostname` clause from `session_cookie_is_secure`
    and decide on `resolved_auth_mode` alone.
    """
    header = login(auth_mode=None, hostname="localhost")
    assert "Secure" not in header


def test_renewal_reissues_the_cookie_with_the_same_flags(login, monkeypatch):
    """Renewal re-sends the cookie so the browser learns the new lifetime, and
    that re-send is a third chance to get the flags wrong — it is where the
    missing `Secure` was most recently copied from.

    Mutation: put the longhand `response.set_cookie(...)` back in
    `api/auth.py::renew_session` without `secure=`.
    """
    import hashlib
    from datetime import datetime, timedelta

    import sqlalchemy as sa

    from db.models import UserSession

    header = login(auth_mode=None, hostname="irb.example.edu")
    token = header.split("=", 1)[1].split(";", 1)[0]
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with SessionLocal() as session:
        row = session.scalar(
            sa.select(UserSession).where(UserSession.token_hash == token_hash)
        )
        row.expires_at = datetime.utcnow() + timedelta(days=2)
        session.commit()

    client = TestClient(create_app())
    client.cookies.set(local_auth.SESSION_COOKIE_NAME, token)
    resp = client.post("/api/auth/session/renew")
    assert resp.status_code == 200, resp.text
    assert resp.json()["renewed"] is True
    reissued = [
        h
        for h in resp.headers.get_list("set-cookie")
        if h.startswith(f"{local_auth.SESSION_COOKIE_NAME}=")
    ]
    assert len(reissued) == 1, reissued
    assert "Secure" in reissued[0] and "HttpOnly" in reissued[0]


def _session_cookie_writers() -> set[str]:
    """Every file under `src/` with a `set_cookie` call naming the session
    cookie, as paths relative to `src/`."""
    writers: set[str] = set()
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "set_cookie" not in text:
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Attribute) and func.attr == "set_cookie"):
                continue
            # BOTH halves of the call. Reading only `node.keywords` was the
            # easy half and it had a hole exactly the shape of the bug: the
            # original longhand blocks passed the name POSITIONALLY
            # (`set_cookie(SESSION_COOKIE_NAME, token, ...)`), so re-inlining
            # one on the federated path — the one route this file cannot
            # drive without the whole mock-OIDC dance — was invisible to the
            # only guard it has.
            values = list(node.args) + [kw.value for kw in node.keywords]
            segments = [ast.get_source_segment(text, v) or "" for v in values]
            if any("SESSION_COOKIE_NAME" in seg for seg in segments):
                writers.add(str(path.relative_to(SRC)))
    return writers


def test_the_session_cookie_is_set_in_exactly_one_place():
    """The structural half, and the one that would have caught the original
    bug. Four routes set this cookie longhand — `api/auth.py` three times and
    `api/desktop.py` once — which is why `Secure` was absent from all four:
    there was no single site for it to be absent from, and no reviewer sees
    four identical seven-line blocks as one decision.

    The federated-callback path is also the only one of the four this file
    cannot drive without walking the whole mock-OIDC dance, so this is what
    holds it.

    Mutation: inline `response.set_cookie(key=local_auth.SESSION_COOKIE_NAME,
    ...)` back into any route. The set grows and this fails by name.

    Second mutation, the one this used to miss: inline it POSITIONALLY —
    `response.set_cookie(local_auth.SESSION_COOKIE_NAME, token, ...)`, which
    is the shape the original four blocks were written in. `_session_cookie_
    writers` read only `node.keywords` until 2026-09-05, so that call was
    invisible to the single guard on the federated path.
    """
    assert _session_cookie_writers() == {"auth/local.py"}
