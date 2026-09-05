"""First-admin bootstrap.

On every sign-in, check whether the signed-in user matches the configured
`BOOTSTRAP_ADMIN_EMAIL` *and* no admin exists yet. If both hold, grant the
admin role and emit an `auth.bootstrap_admin_granted` audit event. Once any
admin exists the bootstrap email is ignored forever.

Two rows are written, not one: `irb_review:admin` in `user_module_roles` (the
mapping migration 0028 used to carry existing admins across) and a
`system_admins` row. Since 2026-09-04 those are different privileges — a
module admin runs one product, a system admin runs the install — and a
recovery path that handed back only the first would leave somebody able to
review protocols on an install nobody can configure.

**Operator note: unset `BOOTSTRAP_ADMIN_EMAIL` once the first admin exists —
or keep it deliberately, as your lockout recovery.**

While it is set, this module is a standing self-promotion path for whoever
controls that address: sign in, and if the install has no working
administrator, become one. Today the window is shut, because
`_an_admin_already_exists` refuses the promotion the moment ANY
`user_module_roles` admin row exists, and `revoke_module_role` /
`grant_module_role` refuse to remove the last one (`LastAdminError`). So the
"no working administrator" state is not reachable through the product.

**The door was deliberately NOT widened when the system tier landed.** One
module admin and no system admin is now a real kind of lockout — nobody can
configure that install — and `_an_admin_already_exists` still answers "an
admin exists" about it, so bootstrap stays shut. Opening it would turn every
install with a module admin into one where control of an email address is
control of the whole install, which is a larger hole than the one it would
fix. Recovery from a lost system tier is direct database access, and only
that — the vendor grant is NOT a second route, because `require_super_admin`
gates nothing today and a live grant therefore confers no access. See
`roles.LastSystemAdminError`, which named it until 2026-09-05.

It is reachable outside the product — a restored database, a hand-run DELETE,
a migration that goes wrong — and that is exactly the situation in which
somebody needs a way back in. This variable is the ONLY remaining one: there
is no per-user delete, no standing admin-creation endpoint (`POST
/api/auth/setup` 404s forever once any user row exists), and no super-admin
self-grant (`api/admin/vendor.py` is gated on institution admin on purpose).

So it is a real decision with two defensible answers, and it should be made
rather than defaulted into:

- **Unset it** after first run, and accept that recovery means direct
  database access.
- **Leave it set**, and treat the address like a credential: an account
  nobody else can receive mail at or authenticate as, because control of it
  is control of the install in any state where the admin rows are gone.

What is not defensible is leaving it set by accident, which is why this is
written down here, in `CLAUDE.md`, and in design.md §16.2 rather than living
in one operator's memory.

**"An admin" means `user_module_roles`, and only that (changed 2026-09-04).**
This module used to ask `users.role` as well. That column is written on three
paths and read for no access decision anywhere, and nothing keeps it in step
with the table that does decide: `grant_module_role` and `revoke_module_role`
never touch it, so demoting an administrator to analyst leaves `role='admin'`
on their row permanently. Asking a drifting column whether an install has an
administrator gave the wrong answer in the direction that matters — a row
saying `admin` while conferring nothing would block the bootstrap promotion
on an install that had no working administrator at all, which is precisely
the lockout this module exists to prevent.

The column is still written (here, `auth.local.create_local_admin`, and
`api.auth._claim_first_admin`) and still shown in the Users list, so it stays
in sync on the paths that set it and drifts on the paths that do not. That is
tolerable only because nothing reads it to decide anything, which
`tests/auth/test_legacy_role_column.py` now asserts structurally rather than
leaving as a claim. There is no per-user delete anywhere in the product
either (see `desktop.main._reset_admin`), so a person can be demoted but
never removed, and their stale `role='admin'` outlives the access it once
described.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from audit.log import record_event
from config import get_settings
from db.models import User, UserModuleRole, UserRole

from .roles import Module, ModuleRole, grant_module_role, grant_system_admin


def _an_admin_already_exists(session: Session) -> bool:
    """Whether anyone can already administer any part of this install.

    **Deliberately not "can anyone administer the WHOLE install".** Since
    migration 0029 two tables confer administration — `user_module_roles` for
    a module and `system_admins` for the install — and this asks only the
    first. So an install with a module admin and no system admin answers True
    here and keeps the bootstrap door shut, even though nobody on it can
    reach settings, identity configuration or vendor access.

    That is the intended reading, argued in the module docstring: widening
    this to the system tier would make control of `BOOTSTRAP_ADMIN_EMAIL`
    control of any install that has a module admin, which is a larger hole
    than the lockout it would close. Recovery from a lost system tier is
    direct database access; the vendor grant is not an alternative to it (see
    `roles.LastSystemAdminError`).

    Within the module tier, one table is the whole answer.
    `user_module_roles` is what the request-layer gates consult, and it is
    where every module admin is recorded: migration 0028 backfilled it from
    `users.role`, and each of the three paths that still sets that column
    (`maybe_grant_bootstrap_admin` below, `auth.local.create_local_admin`,
    `api.auth._claim_first_admin`) writes the module row in the same
    transaction. So there is no reachable state where `users.role` knows
    about an administrator this query does not.

    Asking `users.role` too — which this did until 2026-09-04 — could only
    ever add a false positive: a row that says `admin` and grants nothing,
    left behind by a demotion `grant_module_role` does not mirror into the
    column. Treating that as "this install has an administrator" would keep
    the bootstrap promotion shut on an install that has none.
    """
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
    and no admin exists yet. Returns True if a promotion happened.

    The "are they already an admin" short-circuit is subsumed by
    `_an_admin_already_exists`: if this person holds a module admin role then
    an admin exists, so the check below covers it without consulting
    `users.role`. It used to read that column, which meant a stale
    `role='admin'` on someone whose module role had been revoked kept them
    permanently ineligible for the promotion that would give it back.
    """
    email = (get_settings().bootstrap_admin_email or "").strip().lower()
    if not email or user.email.strip().lower() != email:
        return False

    if _an_admin_already_exists(session):
        return False

    # Written for continuity of the legacy column (the Users list still shows
    # it), never read for a decision — see this module's docstring.
    user.role = UserRole.ADMIN
    grant_module_role(
        user.id, Module.IRB_REVIEW, ModuleRole.ADMIN, session=session, source="bootstrap"
    )
    # The install-wide tier too. This path exists to get somebody back INTO
    # an install that has no working administrator, and a module admin who
    # cannot reach settings, identity configuration or vendor access has not
    # been let back in -- they have been handed one product on an install
    # nobody can configure.
    grant_system_admin(user.id, session=session, source="bootstrap")
    record_event(
        event_type="auth.bootstrap_admin_granted",
        user_id=user.id,
        payload={"email": user.email, "subject_id": user.subject_id},
        session=session,
    )
    return True
