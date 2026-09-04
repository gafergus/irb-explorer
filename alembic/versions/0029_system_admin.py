"""System administrator: a tier of its own, not a tier derived from module roles.

`is_install_admin` meant "admin of ANY module", so administering one product
conferred authority over the whole install. Three reviews found three
escalations riding on that (audit export, `group_map`, `oidc_issuer`), each
patched where it surfaced. The missing concept was a system administrator:
install-scoped, holding every privilege in a waterfall, and NOT implied by
holding several module admin roles at once.

Install-scoped, so it is not a `ModuleRole` value -- the same reason vendor
super-admin is not one. Modelled on `super_admin_grants` minus the expiry and
minus `revoked_at`: a vendor grant's history is the point, while this is a
standing privilege whose revocation is a delete plus an audit event.

**The backfill can only preserve authority, never create it.** Every user it
writes a row for already satisfied "admin of any module" the moment before
this migration ran, which is exactly the authority `require_install_admin`
handed them. Without it a live install wakes up with no system administrator
and no in-product way back in -- the recovery paths (`BOOTSTRAP_ADMIN_EMAIL`,
the vendor tier, direct database access) all assume somebody made a mistake,
not that an upgrade locked the door.

Who gets carried across, in order:

1. Anyone who is admin of EVERY module that has any grants. That set is
   precisely who satisfied `_authorize_identity_change` -- the stand-in for
   this tier that `api/admin/settings.py` added on 2026-09-04 -- so it is the
   set already trusted with the install-wide decision this tier exists for.
2. If (1) is empty and module admins exist at all, every module admin. Only
   reachable on a multi-module install whose admins are disjoint, which no
   install has today; it re-states the old (wrong) privilege for that install
   rather than leaving it unadministered, and an administrator can then narrow
   it through the Users screen. Leaving an institution locked out is the worse
   failure of the two.

No audit event is written here. `record_event` chains under a lock against a
live `audit_chain_head`, and a migration is not a request: the honest record
of what this did is the migration itself plus the rows it wrote.

Revision ID: 0029_system_admin
Revises: 0028_identity_and_module_roles
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision = "0029_system_admin"
down_revision = "0028_identity_and_module_roles"
branch_labels = None
depends_on = None


def _backfill_user_ids(conn: Connection) -> list[str]:
    """Which existing users become system administrators. See the module
    docstring for why these and not others."""
    rows = conn.execute(
        sa.text("SELECT user_id, module, role FROM user_module_roles")
    ).fetchall()
    if not rows:
        return []

    modules = {module for _uid, module, _role in rows}
    admin_modules: dict[str, set[str]] = {}
    for user_id, module, role in rows:
        if role == "admin":
            admin_modules.setdefault(user_id, set()).add(module)
    if not admin_modules:
        return []

    complete = [uid for uid, held in admin_modules.items() if held == modules]
    return sorted(complete) if complete else sorted(admin_modules)


def upgrade() -> None:
    op.create_table(
        "system_admins",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("granted_by", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("granted_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_system_admins_user_id", "system_admins", ["user_id"])

    conn = op.get_bind()
    for user_id in _backfill_user_ids(conn):
        # `granted_by` is left null: nobody granted these, the upgrade
        # carried them across, and naming an arbitrary user as the granter
        # would put a false statement in a table people read for provenance.
        conn.execute(
            sa.text(
                "INSERT INTO system_admins (id, user_id, granted_at) "
                "VALUES (:id, :uid, CURRENT_TIMESTAMP)"
            ),
            {"id": str(uuid.uuid4()), "uid": user_id},
        )


def downgrade() -> None:
    op.drop_index("ix_system_admins_user_id", "system_admins")
    op.drop_table("system_admins")
