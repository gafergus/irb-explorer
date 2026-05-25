"""Add retention_purged_at tombstones to documents and llm_calls.

After a sweep, the row is preserved (so the audit trail can still reference
it) and `retention_purged_at` is set; the linked blob storage objects are
deleted via src/storage/backend.delete(). Reads that need the blob check
this column and degrade gracefully.

Revision ID: 0011_retention_tombstones
Revises: 0010_users
Create Date: 2026-05-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011_retention_tombstones"
down_revision = "0010_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.add_column(
            sa.Column("retention_purged_at", sa.DateTime, nullable=True)
        )
    with op.batch_alter_table("llm_calls") as batch:
        batch.add_column(
            sa.Column("retention_purged_at", sa.DateTime, nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("llm_calls") as batch:
        batch.drop_column("retention_purged_at")
    with op.batch_alter_table("documents") as batch:
        batch.drop_column("retention_purged_at")
