"""The /setup screen is the desktop app's single auth gate.

Regression guard: once an admin row exists but the request has no live session
(cookie expired/cleared, or the admin was created out-of-band), the app must
offer a way back in. Before the login step, `admin_exists=true` sent the gate
straight to the connect-LLM step and every API route 401'd with no sign-in path —
the app was unrecoverable. These tests pin the state machine the gate reads.
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("SERVE_FRONTEND", "0")
    from app import create_app

    return TestClient(create_app())


def _status(client: TestClient) -> dict:
    return client.get("/api/desktop/status").json()


def test_fresh_install_has_no_admin_and_no_session(client):
    s = _status(client)
    assert s["admin_exists"] is False
    assert s["has_session"] is False


def test_creating_admin_establishes_a_session(client):
    r = client.post(
        "/api/desktop/setup-admin",
        json={"username": "glen", "password": "MyOwn!Passw0rd"},
    )
    assert r.status_code == 200
    s = _status(client)
    assert s["admin_exists"] is True
    assert s["has_session"] is True


def test_lost_session_is_visible_to_the_gate(client):
    client.post(
        "/api/desktop/setup-admin",
        json={"username": "glen", "password": "MyOwn!Passw0rd"},
    )
    client.cookies.clear()  # returning user whose cookie lapsed
    s = _status(client)
    assert s["admin_exists"] is True
    assert s["has_session"] is False  # → gate shows the login step, not the key step


def test_login_restores_the_session(client):
    client.post(
        "/api/desktop/setup-admin",
        json={"username": "glen", "password": "MyOwn!Passw0rd"},
    )
    client.cookies.clear()

    bad = client.post(
        "/api/auth/local/login", json={"username": "glen", "password": "nope"}
    )
    assert bad.status_code == 401
    assert _status(client)["has_session"] is False

    good = client.post(
        "/api/auth/local/login",
        json={"username": "glen", "password": "MyOwn!Passw0rd"},
    )
    assert good.status_code == 200
    assert _status(client)["has_session"] is True


def test_setup_page_serves_a_login_step(client):
    html = client.get("/setup").text
    assert "step-login" in html
    assert "/api/auth/local/login" in html
