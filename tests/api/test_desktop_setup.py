"""Desktop first-run setup: /api/desktop/* + /setup, local login/logout.

AUTH_MODE=local mounts these routes (src/app.py) and switches
get_current_user to the session-cookie path (src/auth/dependency.py).
IRB_DATA_DIR is redirected to tmp_path so config_store's key/offline files
never touch the developer's real data dir.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import create_app


def _local_client(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("IRB_DATA_DIR", str(tmp_path))
    return TestClient(create_app())


def test_desktop_routes_absent_outside_local_mode(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "disabled")
    client = TestClient(create_app())
    assert client.get("/api/desktop/status").status_code == 404
    assert client.get("/setup").status_code == 404


def test_status_reports_admin_exists_false_initially(monkeypatch, tmp_path):
    client = _local_client(monkeypatch, tmp_path)
    body = client.get("/api/desktop/status").json()
    assert body["admin_exists"] is False
    assert body["configured"] is False


def test_setup_admin_creates_admin_and_sets_cookie(monkeypatch, tmp_path):
    client = _local_client(monkeypatch, tmp_path)
    r = client.post(
        "/api/desktop/setup-admin",
        json={"username": "smeadmin", "password": "s3cure-password"},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert "irb_session" in r.cookies

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    # The desktop's first account is an IRB Review admin, which is what makes
    # it an install admin too — see auth/local.create_local_admin.
    assert me.json()["module_roles"] == {"irb_review": "admin"}

    status = client.get("/api/desktop/status").json()
    assert status["admin_exists"] is True


def test_setup_admin_is_self_closing(monkeypatch, tmp_path):
    client = _local_client(monkeypatch, tmp_path)
    first = client.post(
        "/api/desktop/setup-admin",
        json={"username": "smeadmin", "password": "s3cure-password"},
    )
    assert first.status_code == 200

    second = client.post(
        "/api/desktop/setup-admin",
        json={"username": "someoneelse", "password": "another-password"},
    )
    assert second.status_code == 409


def test_setup_admin_rejects_weak_credentials(monkeypatch, tmp_path):
    client = _local_client(monkeypatch, tmp_path)
    r = client.post(
        "/api/desktop/setup-admin", json={"username": "ab", "password": "short"}
    )
    assert r.status_code == 400


def test_local_login_round_trip(monkeypatch, tmp_path):
    client = _local_client(monkeypatch, tmp_path)
    client.post(
        "/api/desktop/setup-admin",
        json={"username": "smeadmin", "password": "s3cure-password"},
    )
    client.cookies.clear()

    # Without a session, /api/auth/me is unauthorized.
    assert client.get("/api/auth/me").status_code == 401

    login = client.post(
        "/api/auth/local/login",
        json={"username": "smeadmin", "password": "s3cure-password"},
    )
    assert login.status_code == 200
    assert login.json()["module_roles"] == {"irb_review": "admin"}

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["subject_id"] == "local:smeadmin"

    client.post("/api/auth/local/logout")
    assert client.get("/api/auth/me").status_code == 401


def test_local_login_rejects_wrong_password(monkeypatch, tmp_path):
    client = _local_client(monkeypatch, tmp_path)
    client.post(
        "/api/desktop/setup-admin",
        json={"username": "smeadmin", "password": "s3cure-password"},
    )
    client.cookies.clear()

    r = client.post(
        "/api/auth/local/login",
        json={"username": "smeadmin", "password": "wrong-password"},
    )
    assert r.status_code == 401


def test_configure_key_and_offline_unchanged(monkeypatch, tmp_path):
    client = _local_client(monkeypatch, tmp_path)
    assert (
        client.post(
            "/api/desktop/configure", json={"mode": "key", "api_key": "sk-test-123"}
        ).status_code
        == 401
    )
    client.post(
        "/api/desktop/setup-admin",
        json={"username": "smeadmin", "password": "s3cure-password"},
    )
    r = client.post("/api/desktop/configure", json={"mode": "key", "api_key": "sk-test-123"})
    assert r.status_code == 200
    assert client.get("/api/desktop/status").json()["has_key"] is True

    r2 = client.post("/api/desktop/configure", json={"mode": "offline"})
    assert r2.status_code == 200
    status = client.get("/api/desktop/status").json()
    assert status["offline"] is True
    assert status["has_key"] is False
