"""Add llm_calls.provider so audit rows distinguish the provider variant
(anthropic_direct vs anthropic_bedrock vs openai_direct vs azure_openai).

Nullable: existing rows pre-date the provider concept; calling them
'anthropic_direct' retroactively would be a lie in the audit log. New rows
always set it.

Revision ID: 0008_llm_call_provider
Revises: 0007_document_kind_width
Create Date: 2026-05-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008_llm_call_provider"
down_revision = "0009"  # 0009_branding from PR #2 — chains after branding
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("llm_calls") as batch:
        batch.add_column(sa.Column("provider", sa.String(32), nullable=True))
        batch.create_index("ix_llm_calls_provider", ["provider"])


def downgrade() -> None:
    with op.batch_alter_table("llm_calls") as batch:
        batch.drop_index("ix_llm_calls_provider")
        batch.drop_column("provider")
