"""app_settings — encrypted runtime config (one row per settings group).

`value_encrypted` is the Fernet-encrypted JSON of a Pydantic settings group.
Reads/writes are mediated by src/settings/store.py.

Revision ID: 0009_app_settings
Revises: 0008_llm_call_provider
Create Date: 2026-05-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009_app_settings"
down_revision = "0008_llm_call_provider"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(32), primary_key=True),
        sa.Column("value_encrypted", sa.LargeBinary, nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
