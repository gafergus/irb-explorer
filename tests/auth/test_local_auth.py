"""src/auth/local.py — password hashing, first-user-is-admin, sessions.

isolated_database (tests/conftest.py) gives every test a fresh SQLite DB
with all migrations applied, so `create_local_admin`'s "no users exist yet"
check is real, not mocked.
"""

from __future__ import annotations

import pytest

from auth import local as local_auth
from db.models import UserRole
from db.session import SessionLocal


def test_hash_and_verify_round_trip():
    hashed = local_auth.hash_password("correct horse battery staple")
    assert local_auth.verify_password("correct horse battery staple", hashed)
    assert not local_auth.verify_password("wrong password", hashed)


def test_verify_password_rejects_malformed_hash():
    assert not local_auth.verify_password("anything", "not-a-real-hash")


def test_create_local_admin_is_first_user_and_is_admin():
    with SessionLocal() as session:
        user = local_auth.create_local_admin("smeadmin", "s3cure-password", session)
        assert user.role == UserRole.ADMIN
        assert user.username == "smeadmin"
        assert user.subject_id == "local:smeadmin"


def test_create_local_admin_is_self_closing():
    with SessionLocal() as session:
        local_auth.create_local_admin("first", "s3cure-password", session)
    with SessionLocal() as session:
        with pytest.raises(LookupError):
            local_auth.create_local_admin("second", "another-password", session)


def test_create_local_admin_rejects_short_username():
    with SessionLocal() as session:
        with pytest.raises(ValueError):
            local_auth.create_local_admin("ab", "s3cure-password", session)


def test_create_local_admin_rejects_short_password():
    with SessionLocal() as session:
        with pytest.raises(ValueError):
            local_auth.create_local_admin("smeadmin", "short", session)


def test_authenticate_succeeds_with_correct_credentials():
    with SessionLocal() as session:
        local_auth.create_local_admin("smeadmin", "s3cure-password", session)
    with SessionLocal() as session:
        user = local_auth.authenticate("smeadmin", "s3cure-password", session)
        assert user.username == "smeadmin"


def test_authenticate_rejects_wrong_password():
    with SessionLocal() as session:
        local_auth.create_local_admin("smeadmin", "s3cure-password", session)
    with SessionLocal() as session:
        with pytest.raises(local_auth.LoginError):
            local_auth.authenticate("smeadmin", "wrong-password", session)


def test_authenticate_rejects_unknown_username():
    with SessionLocal() as session:
        with pytest.raises(local_auth.LoginError):
            local_auth.authenticate("nobody", "whatever-password", session)


def test_authenticate_locks_out_after_repeated_failures():
    local_auth._failed_attempts.clear()
    with SessionLocal() as session:
        local_auth.create_local_admin("smeadmin", "s3cure-password", session)

    with SessionLocal() as session:
        for _ in range(local_auth._MAX_FAILURES):
            with pytest.raises(local_auth.LoginError):
                local_auth.authenticate("smeadmin", "wrong-password", session)
        with pytest.raises(local_auth.LockedOutError):
            local_auth.authenticate("smeadmin", "s3cure-password", session)
    local_auth._failed_attempts.clear()


def test_session_create_lookup_and_revoke():
    with SessionLocal() as session:
        user = local_auth.create_local_admin("smeadmin", "s3cure-password", session)
        user_id = user.id

    with SessionLocal() as session:
        token = local_auth.create_session(user_id, session)

    with SessionLocal() as session:
        found = local_auth.get_user_by_session_token(token, session)
        assert found is not None
        assert found.id == user_id

    with SessionLocal() as session:
        local_auth.revoke_session(token, session)

    with SessionLocal() as session:
        assert local_auth.get_user_by_session_token(token, session) is None


def test_get_user_by_session_token_rejects_garbage_token():
    with SessionLocal() as session:
        assert local_auth.get_user_by_session_token("not-a-real-token", session) is None
