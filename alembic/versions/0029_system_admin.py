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

**The backfill reads `users.role`, not the rows migration 0028 just wrote.**
That distinction is the whole safety of this migration. 0028 maps every
`users.role != 'user'` to `irb_review:admin` — `admin` AND the retired
`reviewer` — because retiring a role downward would silently remove access
somebody had yesterday. On a single-module install (every install today) that
makes *every* module admin an admin of every module present, so deriving this
tier from `user_module_roles` would hand the install-wide tier to every
former `reviewer`: settings, `oidc_issuer`, vendor access and the
install-scoped audit trail. `reviewer` was explicitly the role that granted
knowledge-base and house-voice authority WITHOUT admin
(`require_content_reviewer` on `main`). Promoting it here would be exactly the
escalation this tier exists to make impossible.

An earlier draft of this file justified the derived backfill by saying its
recipients "already satisfied 'admin of any module' the moment before this
migration ran". That reasoning is circular: the rows it read did not exist one
revision earlier, and the authority it pointed at was one 0028 had just
manufactured. `users.role == 'admin'` is the pre-branch source of truth — the
role that gated `/api/admin/*` and `/admin/brand` before either table existed
— and it is the only statement about install-wide authority that this branch
did not write itself.

So: **every user whose pre-upgrade `users.role` is `admin` becomes a system
administrator, and nobody else.** That preserves authority without creating
any. Without it a live install wakes up with no system administrator and no
in-product way back in — the recovery paths (`BOOTSTRAP_ADMIN_EMAIL`, direct
database access) all assume somebody made a mistake, not that an upgrade
locked the door.

If an install genuinely has no `admin` row, it gets no system administrator,
and `BOOTSTRAP_ADMIN_EMAIL` is the way in. That is the honest outcome: an
install with no administrator before the upgrade had none to preserve.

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
    """Which existing users become system administrators.

    `users.role == 'admin'` and nothing else. See the module docstring for why
    this reads the pre-branch column rather than the `user_module_roles` rows
    migration 0028 wrote one revision ago.
    """
    rows = conn.execute(
        sa.text("SELECT id FROM users WHERE role = 'admin'")
    ).fetchall()
    return sorted(user_id for (user_id,) in rows)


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
    # No secondary index on `user_id`: the column is already UNIQUE, and a
    # unique constraint is backed by an index on both SQLite and Postgres. A
    # second non-unique index over the same single column adds write cost and
    # answers no query the first one cannot.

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
    op.drop_table("system_admins")
