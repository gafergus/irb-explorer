"""Auth dependency + OIDC validation + bootstrap admin.

The token-signing harness (`signing_key`, `patch_jwks`, `configured_oidc`,
`make_token`) lives in `tests/auth/conftest.py`, shared with
`test_callback_providers.py` — see that file's docstring for why.
"""

from __future__ import annotations

import time

import pytest
from authlib.jose import jwt
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.auth import router as auth_router
from auth.dependency import (
    AuthUser,
    get_current_user,
    require_any_module_admin,
    require_system_admin,
)
from auth.oidc import AuthError, validate_token
from auth.roles import Module, ModuleRole
from db.models import AuditEvent, User, UserRole
from db.session import SessionLocal
from tests.auth.conftest import CLIENT_ID as _CLIENT_ID
from tests.auth.conftest import ISSUER as _ISSUER
from tests.auth.conftest import KID as _KID
from tests.auth.conftest import make_token as _make_token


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
    # promotion writes an irb_review:admin row AND a system_admins row —
    # both, since 2026-09-04, because a module admin who cannot configure the
    # install is not what `make dev` needs to be usable.
    assert user.module_roles == {Module.IRB_REVIEW: ModuleRole.ADMIN}
    assert user.is_any_module_admin() is True
    assert user.is_system_admin is True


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

    # Seed a different admin first — as a `user_module_roles` row, because
    # that is what "an admin exists" means since 2026-09-04. This used to
    # seed `users.role=ADMIN` alone, which reads as an administrator and
    # confers nothing; `_an_admin_already_exists` no longer counts it, and
    # `tests/auth/test_legacy_role_column.py` says why.
    from auth.roles import grant_module_role

    with SessionLocal() as s:
        seed = User(subject_id="seed", email="seed@x", role=UserRole.USER)
        s.add(seed)
        s.flush()
        grant_module_role(seed.id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=s)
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


# ---- require_system_admin / require_any_module_admin -----------------------


def test_require_system_admin_passes_for_the_first_run_admin(monkeypatch):
    """The dev/bootstrap admin holds the tier, so `make dev` still works.

    Mutation: drop the `grant_system_admin` call from
    `auth/bootstrap.py::maybe_grant_bootstrap_admin`. This 403s.
    """
    monkeypatch.setenv("AUTH_ENABLED", "False")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "g@dev.local")
    user = require_system_admin()(get_current_user(authorization=None))
    assert user.is_system_admin is True


def test_require_system_admin_403s_an_admin_of_every_module(monkeypatch):
    """The property the tier exists for, at the gate itself.

    Holding admin in BOTH modules is not the system tier, so the gate refuses
    it. Mutation: define `is_system_admin` as
    `ADMIN in module_roles.values()` (the old `is_install_admin`), or have
    the gate fall back to `is_any_module_admin()`. This answers 200.
    """
    from fastapi import Depends

    test_app = FastAPI()

    @test_app.get("/system-only")
    def _route(_user=Depends(require_system_admin())) -> dict:
        return {"ok": True}

    both = AuthUser(
        id="u-both",
        subject_id="s-both",
        email="both@e.com",
        module_roles={
            Module.IRB_REVIEW: ModuleRole.ADMIN,
            Module.CONSENT: ModuleRole.ADMIN,
        },
    )
    test_app.dependency_overrides[get_current_user] = lambda: both
    assert TestClient(test_app).get("/system-only").status_code == 403

    # The other direction, so "refuse everyone" would not pass: the same
    # caller with the tier gets through.
    test_app.dependency_overrides[get_current_user] = lambda: both.model_copy(
        update={"is_system_admin": True}
    )
    assert TestClient(test_app).get("/system-only").status_code == 200


def test_a_system_admin_passes_module_gates_for_a_module_they_have_no_role_in():
    """The waterfall, and the 404 it must not produce.

    `require_module_member` 404s a caller with no role in the module —
    hiding a product an institution may not have bought. A system admin holds
    no role in Consent and administers it anyway, so a 404 here would be the
    install's own administrator being told their install does not have a
    module it has.

    Mutation: remove `self.is_system_admin or` from `AuthUser.has_module` or
    from `is_module_admin`. The corresponding assertion answers 404 or 403.
    """
    from fastapi import Depends

    from auth.dependency import require_module_admin, require_module_member

    test_app = FastAPI()

    @test_app.get("/member")
    def _member(_u=Depends(require_module_member(Module.CONSENT))) -> dict:
        return {"ok": True}

    @test_app.get("/admin")
    def _admin(_u=Depends(require_module_admin(Module.CONSENT))) -> dict:
        return {"ok": True}

    system = AuthUser(
        id="u-sys",
        subject_id="s-sys",
        email="sys@e.com",
        module_roles={},
        is_system_admin=True,
    )
    test_app.dependency_overrides[get_current_user] = lambda: system
    client = TestClient(test_app)
    assert client.get("/member").status_code == 200
    assert client.get("/admin").status_code == 200

    # Without the tier the same empty-roles caller is hidden from Consent
    # entirely — so the two 200s above are the waterfall, not a missing gate.
    plain = system.model_copy(update={"is_system_admin": False})
    test_app.dependency_overrides[get_current_user] = lambda: plain
    assert client.get("/member").status_code == 404
    assert client.get("/admin").status_code == 404


def test_require_any_module_admin_403s_for_an_analyst():
    """Override the get_current_user dependency to return a non-admin
    AuthUser and confirm the weakest admin gate still rejects it with 403."""
    from fastapi import APIRouter, Depends

    test_app = FastAPI()
    r = APIRouter()

    @r.get("/admin-only")
    def admin_only(_user=Depends(require_any_module_admin())) -> dict:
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
