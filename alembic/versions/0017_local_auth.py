"""Add local username/password auth (AUTH_MODE=local — the desktop app).

- ``users.username`` (unique, nullable — null for OIDC users) +
  ``users.password_hash`` (nullable).
- ``user_sessions`` table — server-side sessions for the local-auth cookie,
  so logout can actually revoke (a signed cookie alone can't).

Revision ID: 0017_local_auth
Revises: 0016_revision_loop
Create Date: 2026-07-13
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0017_local_auth"
down_revision = "0016_revision_loop"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("username", sa.String(64), nullable=True))
        batch_op.add_column(sa.Column("password_hash", sa.String(255), nullable=True))
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    op.create_table(
        "user_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index(
        "ix_user_sessions_token_hash", "user_sessions", ["token_hash"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ix_user_sessions_token_hash", "user_sessions")
    op.drop_index("ix_user_sessions_user_id", "user_sessions")
    op.drop_table("user_sessions")
    op.drop_index("ix_users_username", "users")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("password_hash")
        batch_op.drop_column("username")
