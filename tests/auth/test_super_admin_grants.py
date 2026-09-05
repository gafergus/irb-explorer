"""An unexpired, unrevoked row IS the privilege.

There is no boolean to drift out of sync with it, and `expires_at` is NOT
NULL so that "forever" cannot be written down.
"""

from datetime import datetime, timedelta

import pytest
import sqlalchemy as sa

from auth.roles import Module, ModuleRole, active_grant, is_super_admin, roles_for
from db.models import SuperAdminGrant, User, UserModuleRole
from db.session import SessionLocal


def _user(s, email: str) -> User:
    row = User(subject_id=f"test:{email}", email=email, role="user")
    s.add(row)
    s.flush()
    return row


def test_expires_at_is_not_nullable():
    """Forever must be unrepresentable, not merely discouraged."""
    with pytest.raises(sa.exc.IntegrityError):
        with SessionLocal() as session:
            admin = _user(session, "admin@x")
            vendor = _user(session, "vendor@x")
            session.add(
                SuperAdminGrant(
                    user_id=vendor.id,
                    granted_by=admin.id,
                    reason="setup",
                    expires_at=None,
                )
            )
            session.flush()


def test_reason_is_not_nullable():
    """The reason surfaces in the audit trail; an unexplained grant is the
    thing a security reviewer is looking for."""
    with pytest.raises(sa.exc.IntegrityError):
        with SessionLocal() as session:
            admin = _user(session, "admin2@x")
            vendor = _user(session, "vendor2@x")
            session.add(
                SuperAdminGrant(
                    user_id=vendor.id,
                    granted_by=admin.id,
                    reason=None,
                    expires_at=datetime.utcnow() + timedelta(hours=1),
                )
            )
            session.flush()


def test_a_user_holds_at_most_one_role_per_module():
    with pytest.raises(sa.exc.IntegrityError):
        with SessionLocal() as session:
            u = _user(session, "dup@x")
            session.add(UserModuleRole(user_id=u.id, module="irb_review", role="analyst"))
            session.flush()
            session.add(UserModuleRole(user_id=u.id, module="irb_review", role="admin"))
            session.flush()


def test_the_same_user_may_hold_different_roles_in_different_modules():
    with SessionLocal() as session:
        u = _user(session, "both@x")
        session.add(UserModuleRole(user_id=u.id, module="irb_review", role="admin"))
        session.add(UserModuleRole(user_id=u.id, module="consent", role="analyst"))
        session.flush()
        held = {
            r.module: r.role
            for r in session.query(UserModuleRole).filter_by(user_id=u.id).all()
        }
    assert held == {"irb_review": "admin", "consent": "analyst"}


def _grant(s, user_id, admin_id, *, hours: float, revoked: bool = False):
    row = SuperAdminGrant(
        user_id=user_id,
        granted_by=admin_id,
        reason="vendor setup",
        granted_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(hours=hours),
        revoked_at=datetime.utcnow() if revoked else None,
    )
    s.add(row)
    s.flush()
    return row


def test_roles_are_returned_per_module():
    with SessionLocal() as s:
        u = _user(s, "lookup@x")
        s.add(UserModuleRole(user_id=u.id, module="irb_review", role="admin"))
        s.add(UserModuleRole(user_id=u.id, module="consent", role="analyst"))
        s.commit()
        uid = u.id
    assert roles_for(uid) == {
        Module.IRB_REVIEW: ModuleRole.ADMIN,
        Module.CONSENT: ModuleRole.ANALYST,
    }


def test_a_live_grant_makes_a_super_admin():
    with SessionLocal() as s:
        a, v = _user(s, "a1@x"), _user(s, "v1@x")
        _grant(s, v.id, a.id, hours=1)
        s.commit()
        vid = v.id
    assert is_super_admin(vid) is True


def test_an_expired_grant_does_not():
    """Checked per request, so expiry takes effect without a re-login."""
    with SessionLocal() as s:
        a, v = _user(s, "a2@x"), _user(s, "v2@x")
        _grant(s, v.id, a.id, hours=-1)
        s.commit()
        vid = v.id
    assert is_super_admin(vid) is False


def test_expiry_is_exclusive_at_the_boundary():
    with SessionLocal() as s:
        a, v = _user(s, "a3@x"), _user(s, "v3@x")
        row = _grant(s, v.id, a.id, hours=1)
        s.commit()
        vid, exact = v.id, row.expires_at
    assert is_super_admin(vid, now=exact - timedelta(seconds=1)) is True
    assert is_super_admin(vid, now=exact) is False


def test_a_revoked_grant_does_not_survive_its_expiry_window():
    with SessionLocal() as s:
        a, v = _user(s, "a4@x"), _user(s, "v4@x")
        _grant(s, v.id, a.id, hours=8, revoked=True)
        s.commit()
        vid = v.id
    assert is_super_admin(vid) is False
    assert active_grant(vid) is None


def test_a_user_with_no_grant_is_not_a_super_admin():
    with SessionLocal() as s:
        u = _user(s, "plain@x")
        s.commit()
        uid = u.id
    assert is_super_admin(uid) is False
