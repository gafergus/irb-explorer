"""Add determinations + stipulations + determination_letters (Stage 5 / R6).

One determination row per submission (unique). ``outcome`` is null until the
analyst decides (HITL gate); ``suggested_outcome`` holds the deterministic
proposal from the confirmed Stage 4 findings. Stipulations are the numbered
Contingent-approval items (analyst-authored until E2). Letters carry
``confirmed_at`` null while a draft — nothing issues a letter until confirmed
(CLAUDE.md).

Revision ID: 0015_determinations_and_letters
Revises: 0014_review_checks_and_findings
Create Date: 2026-07-10
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015_determinations_and_letters"
down_revision = "0014_review_checks_and_findings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "determinations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "submission_id",
            sa.String(36),
            sa.ForeignKey("submissions.id"),
            nullable=False,
        ),
        sa.Column("suggested_outcome", sa.String(20), nullable=True),
        sa.Column("outcome", sa.String(20), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("submission_id", name="uq_determinations_submission"),
    )
    op.create_index(
        "ix_determinations_submission_id", "determinations", ["submission_id"]
    )

    op.create_table(
        "stipulations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "determination_id",
            sa.String(36),
            sa.ForeignKey("determinations.id"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("citation_section_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_stipulations_determination_id", "stipulations", ["determination_id"]
    )

    op.create_table(
        "determination_letters",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "determination_id",
            sa.String(36),
            sa.ForeignKey("determinations.id"),
            nullable=False,
        ),
        sa.Column("template_id", sa.String(64), nullable=False),
        sa.Column("rendered_markdown", sa.Text(), nullable=False),
        sa.Column("token_values", sa.JSON(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("blob_ref", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_determination_letters_determination_id",
        "determination_letters",
        ["determination_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_determination_letters_determination_id", "determination_letters")
    op.drop_table("determination_letters")
    op.drop_index("ix_stipulations_determination_id", "stipulations")
    op.drop_table("stipulations")
    op.drop_index("ix_determinations_submission_id", "determinations")
    op.drop_table("determinations")
