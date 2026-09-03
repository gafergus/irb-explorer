"""An unexpired, unrevoked row IS the privilege.

There is no boolean to drift out of sync with it, and `expires_at` is NOT
NULL so that "forever" cannot be written down.
"""

from datetime import datetime, timedelta

import pytest
import sqlalchemy as sa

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
