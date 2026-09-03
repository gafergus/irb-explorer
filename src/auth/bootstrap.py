"""First-admin bootstrap.

On every sign-in, check whether the signed-in user matches the configured
`BOOTSTRAP_ADMIN_EMAIL` *and* no admin user exists yet. If both hold,
grant the admin role and emit an `auth.bootstrap_admin_granted` audit
event. Once any admin exists — in `users.role` OR in `user_module_roles`,
see `_an_admin_already_exists` — the bootstrap email is ignored forever.

The grant is written to `user_module_roles` as `irb_review:admin`, the same
mapping migration 0028 used to carry existing admins across. Admin of a module
is what makes someone an install admin (`AuthUser.is_install_admin`), so this
one row is what lets the first person through the door — without it a fresh
install has a user table with nobody who can configure anything.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from audit.log import record_event
from config import get_settings
from db.models import User, UserModuleRole, UserRole

from .roles import Module, ModuleRole, grant_module_role


def _an_admin_already_exists(session: Session) -> bool:
    """Whether anyone can already administer this install.

    Asks both tables, because two different things have been "admin" here.
    `users.role` is the retiring global column, still set by the desktop
    first-run path and still what migration 0028 read. `user_module_roles` is
    what the request-layer gates actually consult, and it is the only place a
    federated admin or a `POST /api/auth/setup` admin is recorded — a mock
    install's first admin has an `irb_review:admin` row and nothing else.

    Missing the second table would reopen the bootstrap promotion on an
    install that already has an administrator, which is the one thing this
    function exists to prevent.
    """
    if session.scalar(select(User.id).where(User.role == UserRole.ADMIN).limit(1)):
        return True
    return (
        session.scalar(
            select(UserModuleRole.user_id)
            .where(UserModuleRole.role == ModuleRole.ADMIN.value)
            .limit(1)
        )
        is not None
    )


def maybe_grant_bootstrap_admin(user: User, session: Session) -> bool:
    """Promote `user` to admin if they're the configured bootstrap email
    and no admin exists yet. Returns True if a promotion happened."""
    email = (get_settings().bootstrap_admin_email or "").strip().lower()
    if not email or user.email.strip().lower() != email:
        return False

    if user.role == UserRole.ADMIN:
        return False

    if _an_admin_already_exists(session):
        return False

    user.role = UserRole.ADMIN
    grant_module_role(
        user.id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session, source="bootstrap"
    )
    record_event(
        event_type="auth.bootstrap_admin_granted",
        user_id=user.id,
        payload={"email": user.email, "subject_id": user.subject_id},
        session=session,
    )
    return True
