"""Renewal, restored on an honest footing.

`/api/auth/callback` under `local` used to accept whatever `irb_session`
cookie it was handed and mint a fresh 30-day one from it. That was renewal in
effect, and three things were wrong with it: the route is unauthenticated, so
nobody had to prove anything; it MINTED rather than extended, so an expired or
revoked token worked exactly as well as a live one; and it renewed on every
call, so a session could be carried forward forever. The last fix wave made
that route 501 and took the capability with it.

This is the capability back, without the mechanism:
`POST /api/auth/session/renew` runs behind `get_current_user`, slides
`user_sessions.expires_at` on a row that is live *right now*, and only when the
session is within `SESSION_RENEW_WITHIN` of expiring.

Every test here asserts one of those three properties, and the file asserts
both directions of each — that renewal works, and that it refuses. A file
holding only the first half would pass with `live_session` deleted.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app import create_app
from auth import local as local_auth
from db.models import AuditEvent, UserSession
from db.session import SessionLocal

USERNAME = "deskadmin"
PASSWORD = "s3cure-password"


@pytest.fixture
def signed_in(tmp_path, monkeypatch, settings_store) -> TestClient:
    """A desktop-shaped install with a real signed-in session cookie.

    A genuine `POST /api/auth/local/login`, not a fabricated row: renewal is
    about the session the app actually issues, and a hand-built `UserSession`
    would not prove the cookie the login sets is the one this route accepts.
    """
    settings_store.put_auth_provider("local")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "True")
    client = TestClient(create_app())
    with SessionLocal() as session:
        local_auth.create_local_admin(USERNAME, PASSWORD, session)
    resp = client.post(
        "/api/auth/local/login", json={"username": USERNAME, "password": PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    assert client.cookies.get(local_auth.SESSION_COOKIE_NAME)
    return client


def _session_row(token: str) -> UserSession:
    import hashlib

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with SessionLocal() as session:
        return session.scalar(
            sa.select(UserSession).where(UserSession.token_hash == token_hash)
        )


def _set_expiry(token: str, expires_at: datetime) -> None:
    import hashlib

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with SessionLocal() as session:
        row = session.scalar(
            sa.select(UserSession).where(UserSession.token_hash == token_hash)
        )
        row.expires_at = expires_at
        session.commit()


def _renewal_events() -> list[AuditEvent]:
    with SessionLocal() as session:
        return list(
            session.scalars(
                sa.select(AuditEvent)
                .where(AuditEvent.event_type == "auth.session_renewed")
                .order_by(AuditEvent.seq)
            ).all()
        )


# --- it renews ---------------------------------------------------------------


def test_a_session_close_to_expiry_renews(signed_in):
    """The capability itself: a live session inside the window slides forward
    to a full `SESSION_TTL` from now, and the row on disk says so.

    Mutation: make `local_auth.renew_session` return `(row, False)` without
    touching `expires_at`. The response still parses; `renewed` and the row's
    date both fail here.
    """
    token = signed_in.cookies.get(local_auth.SESSION_COOKIE_NAME)
    _set_expiry(token, datetime.utcnow() + timedelta(days=2))

    resp = signed_in.post("/api/auth/session/renew")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["renewed"] is True

    row = _session_row(token)
    remaining = row.expires_at - datetime.utcnow()
    assert remaining > local_auth.SESSION_TTL - timedelta(minutes=1)
    assert row.revoked_at is None
    # The same token, still. Renewal extends a session; it does not issue one.
    assert signed_in.cookies.get(local_auth.SESSION_COOKIE_NAME) == token


def test_a_renewed_session_keeps_working(signed_in):
    """The point of renewing, asserted rather than assumed: the cookie that
    came back still authenticates. Without this, a renewal that revoked the
    row and returned a date would pass every other test in this file."""
    token = signed_in.cookies.get(local_auth.SESSION_COOKIE_NAME)
    _set_expiry(token, datetime.utcnow() + timedelta(days=2))
    signed_in.post("/api/auth/session/renew")
    assert signed_in.get("/api/auth/me").status_code == 200


def test_renewal_is_recorded_once(signed_in):
    """An identity lifetime being extended is worth a row in the trail — and
    exactly one, which is what the threshold buys.

    Mutation: delete the threshold check in `renew_session`. The second call
    then writes a second event and this fails at 2.
    """
    token = signed_in.cookies.get(local_auth.SESSION_COOKIE_NAME)
    _set_expiry(token, datetime.utcnow() + timedelta(days=2))
    signed_in.post("/api/auth/session/renew")
    signed_in.post("/api/auth/session/renew")  # now 30 days out: nothing to do

    events = _renewal_events()
    assert len(events) == 1
    assert set(events[0].payload) == {"session_id", "expires_at"}


# --- it does not renew ------------------------------------------------------


def test_a_fresh_session_is_not_rewritten_on_every_ask(signed_in):
    """The threshold. Without one this is a database write and an audit row
    per request — the shape of the defect `auth.roles._refusal_is_news` exists
    to stop, arriving by a different route.

    200 rather than an error, deliberately: "nothing needed doing" is an
    answer, and a client that polls should read `renewed`, not a status code.

    Mutation: delete the `SESSION_RENEW_WITHIN` comparison. `renewed` becomes
    True and `expires_at` moves.
    """
    token = signed_in.cookies.get(local_auth.SESSION_COOKIE_NAME)
    before = _session_row(token).expires_at

    resp = signed_in.post("/api/auth/session/renew")
    assert resp.status_code == 200
    assert resp.json()["renewed"] is False
    assert _session_row(token).expires_at == before
    assert _renewal_events() == []


def test_an_expired_session_is_not_resurrected(signed_in):
    """The failure the old callback had. An expired token must buy nothing.

    Asserted at both layers on purpose. The HTTP 401 alone would pass even if
    `renew_session` were willing, because `get_current_user` rejects a stale
    cookie before the route runs — so the unit assertion below is the one that
    actually pins `live_session`'s expiry check.

    Mutation: drop the `expires_at` comparison from `local_auth.live_session`.
    """
    token = signed_in.cookies.get(local_auth.SESSION_COOKIE_NAME)
    _set_expiry(token, datetime.utcnow() - timedelta(minutes=1))

    with SessionLocal() as session:
        assert local_auth.renew_session(token, session) is None

    assert signed_in.post("/api/auth/session/renew").status_code == 401
    assert _session_row(token).expires_at < datetime.utcnow(), "still expired"
    assert _renewal_events() == []


def test_a_revoked_session_is_not_renewed(signed_in):
    """Logout has to mean logout. Same two layers, same reason.

    Mutation: drop the `revoked_at` check from `local_auth.live_session`.
    """
    token = signed_in.cookies.get(local_auth.SESSION_COOKIE_NAME)
    _set_expiry(token, datetime.utcnow() + timedelta(days=2))
    with SessionLocal() as session:
        local_auth.revoke_session(token, session)

    with SessionLocal() as session:
        assert local_auth.renew_session(token, session) is None

    assert signed_in.post("/api/auth/session/renew").status_code == 401
    assert _session_row(token).revoked_at is not None
    assert _renewal_events() == []


def test_renewal_requires_a_session_in_the_first_place(signed_in):
    """No cookie, no renewal — and the refusal comes from the auth dependency,
    not from anything this route decides. That is the whole difference from
    the unauthenticated callback it replaces.

    Mutation: remove `Depends(get_current_user)` from the route signature.
    This becomes the 400 the route raises for a missing cookie, not a 401.
    """
    signed_in.cookies.clear()
    assert signed_in.post("/api/auth/session/renew").status_code == 401


def test_the_callback_did_not_quietly_come_back(signed_in):
    """Renewal is restored; the mechanism is not. `/api/auth/callback` is the
    OIDC redirect handler and `local` has no OIDC dance to finish, so it stays
    501 — with a live session cookie on the request, which is exactly the
    shape that used to be minted from."""
    resp = signed_in.get("/api/auth/callback", follow_redirects=False)
    assert resp.status_code == 501


# --- the extension and its audit row are one fact -----------------------------


def test_a_failed_audit_write_leaves_the_session_unrenewed(signed_in, monkeypatch):
    """An unaudited renewal must not be reachable.

    `local_auth.renew_session` used to commit the new `expires_at` itself,
    before the route wrote `auth.session_renewed`. A `record_event` that then
    failed — the audit chain head is a serialized lock and a full disk or a
    lock timeout is a real failure mode — left a session extended by thirty
    days with nothing in the trail saying it had been. That is exactly the
    property the rest of this file exists to establish, defeated by ordering
    rather than by logic.

    The renewal now flushes and the route commits both rows together, the way
    `grant_module_role` and `api/admin/users.py` already do.

    Mutation: put `session.commit()` back after `row.expires_at = ...` in
    `auth/local.py::renew_session`. The expiry then moves despite the raise,
    and the first assertion fails. (The second would still pass, which is why
    the on-disk expiry is checked and not just the absence of the event.)
    """
    import api.auth as auth_api

    token = signed_in.cookies.get(local_auth.SESSION_COOKIE_NAME)
    _set_expiry(token, datetime.utcnow() + timedelta(days=2))
    before = _session_row(token).expires_at

    def _boom(*args, **kwargs):
        raise RuntimeError("audit chain unavailable")

    monkeypatch.setattr(auth_api, "record_event", _boom)
    with pytest.raises(RuntimeError):
        signed_in.post("/api/auth/session/renew")

    assert _session_row(token).expires_at == before, (
        "the renewal committed without the audit row that records it"
    )
    assert _renewal_events() == []
