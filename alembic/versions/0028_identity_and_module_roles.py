"""Identity: per-module roles and time-limited vendor elevation.

`reviewer` disappears. SME ask 4.3 Q2 (2026-08-15) asked for a subject-matter
reviewer distinct from a system administrator and answered "Yes"; the product
owner reversed that on 2026-09-03 after the constraint was put to them. The
consequence is deliberate and recorded in the spec: an institution admin
regains control of what the model is taught. Existing reviewers map to
`irb_review:admin`, which is the role that keeps their access working.

Revision ID: 0028_identity_and_module_roles
Revises: 0027_clarification_letters
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import op

revision = "0028_identity_and_module_roles"
down_revision = "0027_clarification_letters"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_module_roles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("module", sa.String(32), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("granted_by", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("granted_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("user_id", "module", name="uq_user_module"),
    )
    op.create_index(
        "ix_user_module_roles_user_id", "user_module_roles", ["user_id"]
    )
    op.create_table(
        "super_admin_grants",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column(
            "granted_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("granted_at", sa.DateTime, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.Column("revoked_at", sa.DateTime, nullable=True),
    )
    op.create_index(
        "ix_super_admin_grants_user_id", "super_admin_grants", ["user_id"]
    )

    # Carry every existing user across. `user` becomes an IRB Review analyst;
    # `reviewer` and `admin` both become IRB Review admins -- reviewer because
    # the role is being retired upward, not downward, and demoting a person
    # mid-upgrade would silently remove access they had yesterday.
    #
    # Each row's id is a fresh uuid4, not a derivation of user_id: a
    # derived id like f"{user_id}-irb" runs past 36 characters and silently
    # overflows String(36) on SQLite while Postgres rejects it outright --
    # the failure would only ever show up on the deploy that matters.
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, role FROM users")).fetchall()
    for user_id, role in rows:
        module_role = "analyst" if role == "user" else "admin"
        conn.execute(
            sa.text(
                "INSERT INTO user_module_roles "
                "(id, user_id, module, role, granted_at) "
                "VALUES (:id, :uid, 'irb_review', :role, CURRENT_TIMESTAMP)"
            ),
            {"id": str(uuid.uuid4()), "uid": user_id, "role": module_role},
        )


def downgrade() -> None:
    op.drop_index("ix_super_admin_grants_user_id", "super_admin_grants")
    op.drop_table("super_admin_grants")
    op.drop_index("ix_user_module_roles_user_id", "user_module_roles")
    op.drop_table("user_module_roles")
