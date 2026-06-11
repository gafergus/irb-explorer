"""Add jurisdictional_checks table for Stage 2 gate LLM results + analyst HITL.

One row per gate per submission. The LLM result (gate, result, evidence_excerpt,
reasoning, confidence, citation_section_id) is written after each gate run;
analyst_* fields are null until the analyst acts (design.md §3.3 constraint 3).

Revision ID: 0012_jurisdictional_checks
Revises: 0011_retention_tombstones
Create Date: 2026-06-10
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012_jurisdictional_checks"
down_revision = "0011_retention_tombstones"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "jurisdictional_checks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("submission_id", sa.String(36), sa.ForeignKey("submissions.id"), nullable=False),
        sa.Column("gate", sa.String(24), nullable=False),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("evidence_excerpt", sa.Text, nullable=True),
        sa.Column("reasoning", sa.Text, nullable=True),
        sa.Column("confidence", sa.String(8), nullable=True),
        sa.Column("citation_section_id", sa.String(64), nullable=True),
        sa.Column("llm_call_id", sa.String(36), sa.ForeignKey("llm_calls.id"), nullable=True),
        sa.Column("prompt_version", sa.String(32), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column("analyst_decision", sa.String(16), nullable=True),
        sa.Column("analyst_action", sa.String(24), nullable=True),
        sa.Column("analyst_reason_code", sa.String(32), nullable=True),
        sa.Column("analyst_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("analyst_decided_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint(
            "submission_id",
            "gate",
            name="uq_jurisdictional_checks_submission_gate",
        ),
    )
    op.create_index(
        "ix_jurisdictional_checks_submission_id",
        "jurisdictional_checks",
        ["submission_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_jurisdictional_checks_submission_id",
        table_name="jurisdictional_checks",
    )
    op.drop_table("jurisdictional_checks")
