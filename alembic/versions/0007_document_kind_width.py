"""v0.3 fix: widen documents.kind from String(16) to String(32).

Revision ID: 0007_document_kind_width
Revises: 0006_studies
Create Date: 2026-05-23
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_document_kind_width"
down_revision = "0006_studies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.alter_column(
            "kind",
            existing_type=sa.String(16),
            type_=sa.String(32),
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.alter_column(
            "kind",
            existing_type=sa.String(32),
            type_=sa.String(16),
            existing_nullable=False,
        )
