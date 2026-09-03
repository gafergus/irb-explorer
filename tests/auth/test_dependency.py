"""Auth dependency + OIDC validation + bootstrap admin.

Token signing/verification uses a per-test RSA key pair via authlib. The
JWKS HTTP fetch is patched to return the public half, so the validator
runs end-to-end without network.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from authlib.jose import JsonWebKey, jwt
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.auth import router as auth_router
from auth.dependency import AuthUser, get_current_user, require_install_admin
from auth.oidc import AuthError, reset_jwks_cache, validate_token
from auth.roles import Module, ModuleRole
from db.models import AuditEvent, User, UserRole
from db.session import SessionLocal
from settings.models import AuthSettings
from settings.store import SettingsGroup, set_group

_ISSUER = "https://idp.test.example/realm"
_CLIENT_ID = "irb-test-client"
_KID = "test-key-1"


@pytest.fixture
def signing_key() -> JsonWebKey:
    """Per-test RSA key pair. The private half signs; the public half is
    served as JWKS by the patched _fetch_jwks."""
    return JsonWebKey.generate_key("RSA", 2048, options={"kid": _KID}, is_private=True)


@pytest.fixture(autouse=True)
def _reset_jwks_each_test() -> None:
    reset_jwks_cache()


@pytest.fixture
def patch_jwks(monkeypatch: pytest.MonkeyPatch, signing_key: JsonWebKey) -> None:
    """Make _fetch_jwks return our public JWK set instead of hitting HTTP."""
    public_jwk = signing_key.as_dict(is_private=False)
    jwks = {"keys": [public_jwk]}

    def fake_fetch(_issuer: str) -> dict[str, Any]:
        return jwks

    monkeypatch.setattr("auth.oidc._fetch_jwks", fake_fetch)


@pytest.fixture
def configured_oidc() -> None:
    set_group(
        SettingsGroup.AUTH,
        AuthSettings(
            mode="direct_oidc",
            oidc_issuer=_ISSUER,
            oidc_client_id=_CLIENT_ID,
        ),
    )


def _make_token(
    signing_key: JsonWebKey,
    *,
    sub: str = "user-1",
    email: str = "alice@example.edu",
    name: str | None = "Alice",
    institution: str | None = None,
    aud: str | None = _CLIENT_ID,
    iss: str = _ISSUER,
    expired: bool = False,
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": iss,
        "sub": sub,
        "email": email,
        "iat": now,
        "exp": now - 60 if expired else now + 600,
    }
    if aud is not None:
        payload["aud"] = aud
    if name is not None:
        payload["name"] = name
    if institution is not None:
        payload["institution"] = institution
    header = {"alg": "RS256", "kid": _KID}
    return jwt.encode(header, payload, signing_key).decode("ascii")


@pytest.fixture
def app(configured_oidc: None) -> FastAPI:
    a = FastAPI()
    a.include_router(auth_router)
    return a


# ---- auth disabled (dev) path -----------------------------------------------


def test_get_current_user_returns_dev_user_when_auth_disabled(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "False")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "g@dev.local")
    user = get_current_user(authorization=None)
    assert isinstance(user, AuthUser)
    assert user.email == "g@dev.local"
    # Dev user is auto-admin because it matches BOOTSTRAP_ADMIN_EMAIL. The
    # promotion writes an irb_review:admin row, which is what a gate reads.
    assert user.module_roles == {Module.IRB_REVIEW: ModuleRole.ADMIN}
    assert user.is_install_admin is True


def test_dev_user_persisted_and_reused_across_calls(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "False")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "g@dev.local")
    u1 = get_current_user(authorization=None)
    u2 = get_current_user(authorization=None)
    assert u1.id == u2.id


# ---- bearer token validation (production path) -----------------------------


def test_validate_token_accepts_well_formed_token(
    monkeypatch, configured_oidc, patch_jwks, signing_key
):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    token = _make_token(signing_key)
    claims = validate_token(token)
    assert claims["sub"] == "user-1"
    assert claims["email"] == "alice@example.edu"


def test_validate_token_rejects_wrong_issuer(
    monkeypatch, configured_oidc, patch_jwks, signing_key
):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    token = _make_token(signing_key, iss="https://attacker.example/")
    with pytest.raises(AuthError, match="Invalid token"):
        validate_token(token)


def test_validate_token_rejects_expired_token(
    monkeypatch, configured_oidc, patch_jwks, signing_key
):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    token = _make_token(signing_key, expired=True)
    with pytest.raises(AuthError, match="Invalid token"):
        validate_token(token)


def test_validate_token_rejects_missing_sub(
    monkeypatch, configured_oidc, patch_jwks, signing_key
):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    # Build a token without sub.
    now = int(time.time())
    payload = {
        "iss": _ISSUER,
        "aud": _CLIENT_ID,
        "email": "alice@example.edu",
        "iat": now,
        "exp": now + 600,
    }
    token = jwt.encode({"alg": "RS256", "kid": _KID}, payload, signing_key).decode()
    with pytest.raises(AuthError, match="sub"):
        validate_token(token)


def test_validate_token_fails_when_oidc_not_configured(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    # No set_group(AUTH) was called — defaults have oidc_issuer=None.
    with pytest.raises(AuthError, match="OIDC not configured"):
        validate_token("any-token")


# ---- user upsert + bootstrap admin -----------------------------------------


def test_first_login_creates_user_row(
    monkeypatch, configured_oidc, patch_jwks, signing_key, app
):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    token = _make_token(signing_key, sub="oidc-sub-42", email="bob@hospital.org")
    client = TestClient(app)

    resp = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["email"] == "bob@hospital.org"
    assert body["subject_id"] == "oidc-sub-42"

    with SessionLocal() as s:
        row = s.scalar(select(User).where(User.subject_id == "oidc-sub-42"))
    assert row is not None
    assert row.email == "bob@hospital.org"
    # institution falls back to the email domain when no claim is set.
    assert row.institution == "hospital.org"
    assert row.last_login_at is not None


def test_bootstrap_admin_promotes_matching_email_on_first_login(
    monkeypatch, configured_oidc, patch_jwks, signing_key, app
):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "gallenferguson@gmail.com")

    token = _make_token(
        signing_key, sub="g-sub", email="gallenferguson@gmail.com"
    )
    client = TestClient(app)
    resp = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200
    assert resp.json()["module_roles"] == {"irb_review": "admin"}

    with SessionLocal() as s:
        rows = s.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "auth.bootstrap_admin_granted"
            )
        ).all()
    assert len(rows) == 1


def test_bootstrap_admin_skipped_once_an_admin_exists(
    monkeypatch, configured_oidc, patch_jwks, signing_key, app
):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "g@example.com")

    # Seed a different admin first.
    with SessionLocal() as s:
        s.add(User(subject_id="seed", email="seed@x", role=UserRole.ADMIN))
        s.commit()

    token = _make_token(signing_key, sub="g-sub", email="g@example.com")
    client = TestClient(app)
    resp = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200
    # Despite matching bootstrap email, no promotion — admin already exists,
    # so no module role was granted and this person can reach nothing yet.
    assert resp.json()["module_roles"] == {}


def test_bootstrap_admin_skipped_when_the_only_admin_is_a_module_role():
    """The branch `_an_admin_already_exists` was widened for.

    A mock install's first admin -- created by POST /api/auth/setup, or
    granted by `map_groups` on a federated login -- may hold nothing but an
    `irb_review:admin` row. `users.role` says USER. Asking only that retiring
    column would answer "no admin exists" about an install that plainly has
    one, and re-open the bootstrap promotion on it.
    """
    from auth.bootstrap import maybe_grant_bootstrap_admin
    from auth.roles import Module, ModuleRole, grant_module_role, roles_for

    with SessionLocal() as s:
        # An administrator recorded ONLY where the gates actually look.
        incumbent = User(
            subject_id="mock:incumbent", email="incumbent@uni.test", role=UserRole.USER
        )
        s.add(incumbent)
        s.flush()
        grant_module_role(
            incumbent.id,
            Module.IRB_REVIEW,
            ModuleRole.ADMIN,
            session=s,
            source="setup",
        )
        s.commit()
        assert (
            s.scalar(select(User.id).where(User.role == UserRole.ADMIN)) is None
        ), "precondition: nothing is admin via the retiring users.role column"

        newcomer = User(
            subject_id="oidc-newcomer", email="g@example.com", role=UserRole.USER
        )
        s.add(newcomer)
        s.flush()
        newcomer_id = newcomer.id

        import os

        os.environ["BOOTSTRAP_ADMIN_EMAIL"] = "g@example.com"
        try:
            assert maybe_grant_bootstrap_admin(newcomer, s) is False
        finally:
            os.environ.pop("BOOTSTRAP_ADMIN_EMAIL", None)
        s.commit()

    assert roles_for(newcomer_id) == {}


def test_subsequent_login_updates_email_and_last_login(
    monkeypatch, configured_oidc, patch_jwks, signing_key, app
):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    client = TestClient(app)
    t1 = _make_token(signing_key, sub="s-1", email="old@e.com")
    client.get("/api/auth/me", headers={"Authorization": f"Bearer {t1}"})
    t2 = _make_token(signing_key, sub="s-1", email="new@e.com")
    client.get("/api/auth/me", headers={"Authorization": f"Bearer {t2}"})

    with SessionLocal() as s:
        rows = s.scalars(select(User).where(User.subject_id == "s-1")).all()
    assert len(rows) == 1
    assert rows[0].email == "new@e.com"


# ---- HTTP-surface error paths ----------------------------------------------


def test_me_endpoint_401_without_bearer(monkeypatch, configured_oidc, app):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    client = TestClient(app)
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401
    assert "WWW-Authenticate" in resp.headers


def test_me_endpoint_401_with_invalid_token(
    monkeypatch, configured_oidc, patch_jwks, app
):
    monkeypatch.setenv("AUTH_ENABLED", "True")
    client = TestClient(app)
    resp = client.get(
        "/api/auth/me", headers={"Authorization": "Bearer not-a-real-jwt"}
    )
    assert resp.status_code == 401


# ---- require_install_admin -----------------------------------------------------------


def test_require_install_admin_passes_for_admin_user(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "False")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "g@dev.local")
    user = require_install_admin()(get_current_user(authorization=None))
    assert user.is_install_admin is True


def test_require_install_admin_403s_for_non_admin():
    """Override the get_current_user dependency to return a non-admin
    AuthUser and confirm the install gate rejects it with 403."""
    from fastapi import APIRouter, Depends

    test_app = FastAPI()
    r = APIRouter()

    @r.get("/admin-only")
    def admin_only(_user=Depends(require_install_admin())) -> dict:
        return {"ok": True}

    test_app.include_router(r)

    def _non_admin() -> AuthUser:
        return AuthUser(
            id="u-1",
            subject_id="s-1",
            email="alice@e.com",
            module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
        )

    test_app.dependency_overrides[get_current_user] = _non_admin
    client = TestClient(test_app)
    resp = client.get("/admin-only")
    assert resp.status_code == 403
    assert "Admin" in resp.json()["detail"]
