"""users table + nullable user_id_fk on audit_events and submissions.

`audit_events.user_id` (String(64)) is preserved for grep-friendly
continuity with pre-auth rows; new code populates `user_id_fk` alongside.
Same pattern for `submissions.analyst_id` / `analyst_user_id_fk`.

Revision ID: 0010_users
Revises: 0009_app_settings
Create Date: 2026-05-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_users"
down_revision = "0009_app_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("subject_id", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("institution", sa.String(255), nullable=True),
        sa.Column("role", sa.String(16), nullable=False, server_default="user"),
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column("last_login_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_users_subject_id", "users", ["subject_id"], unique=True)
    op.create_index("ix_users_email", "users", ["email"])

    with op.batch_alter_table("audit_events") as batch:
        batch.add_column(sa.Column("user_id_fk", sa.String(36), nullable=True))
        batch.create_foreign_key(
            "fk_audit_events_user_id_fk_users",
            "users",
            ["user_id_fk"],
            ["id"],
        )

    with op.batch_alter_table("submissions") as batch:
        batch.add_column(
            sa.Column("analyst_user_id_fk", sa.String(36), nullable=True)
        )
        batch.create_foreign_key(
            "fk_submissions_analyst_user_id_fk_users",
            "users",
            ["analyst_user_id_fk"],
            ["id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("submissions") as batch:
        batch.drop_constraint(
            "fk_submissions_analyst_user_id_fk_users", type_="foreignkey"
        )
        batch.drop_column("analyst_user_id_fk")
    with op.batch_alter_table("audit_events") as batch:
        batch.drop_constraint(
            "fk_audit_events_user_id_fk_users", type_="foreignkey"
        )
        batch.drop_column("user_id_fk")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_index("ix_users_subject_id", table_name="users")
    op.drop_table("users")
