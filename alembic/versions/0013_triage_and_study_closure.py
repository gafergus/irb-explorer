"""Add triage_classifications table (Stage 3 HITL) and studies.closed_at.

One row per submission in triage_classifications (unique constraint enforced).
The LLM result (proposed_review_type, subpart_b/c/d, evidence_excerpt,
reasoning, confidence) is written after the classification run;
analyst_* fields are null until the analyst acts (design.md §3.3 constraint 3).

studies.closed_at records the timestamp when a study transitions to
StudyStatus.CLOSED — used by the retention sweeper and for study lifecycle
reporting.

Revision ID: 0013_triage_and_study_closure
Revises: 0012_jurisdictional_checks
Create Date: 2026-06-11
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013_triage_and_study_closure"
down_revision = "0012_jurisdictional_checks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "triage_classifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "submission_id",
            sa.String(36),
            sa.ForeignKey("submissions.id"),
            nullable=False,
        ),
        sa.Column("proposed_review_type", sa.String(32), nullable=False),
        sa.Column("subpart_b", sa.Boolean, nullable=True),
        sa.Column("subpart_c", sa.Boolean, nullable=True),
        sa.Column("subpart_d", sa.Boolean, nullable=True),
        sa.Column("evidence_excerpt", sa.Text, nullable=True),
        sa.Column("reasoning", sa.Text, nullable=True),
        sa.Column("confidence", sa.String(8), nullable=True),
        sa.Column(
            "llm_call_id",
            sa.String(36),
            sa.ForeignKey("llm_calls.id"),
            nullable=True,
        ),
        sa.Column("prompt_version", sa.String(32), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column("analyst_review_type", sa.String(32), nullable=True),
        sa.Column("analyst_action", sa.String(24), nullable=True),
        sa.Column("analyst_reason_code", sa.String(32), nullable=True),
        sa.Column(
            "analyst_user_id",
            sa.String(36),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
        sa.Column("analyst_decided_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint(
            "submission_id",
            name="uq_triage_classifications_submission",
        ),
    )
    op.create_index(
        "ix_triage_classifications_submission_id",
        "triage_classifications",
        ["submission_id"],
    )
    op.add_column("studies", sa.Column("closed_at", sa.DateTime(), nullable=True))
    # Composite index for the retention sweeper: filters on (status, closed_at)
    # to find studies that are closed AND whose closure timestamp precedes the
    # purge window cutoff without a full table scan.
    op.create_index(
        "ix_studies_status_closed_at",
        "studies",
        ["status", "closed_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_studies_status_closed_at", table_name="studies")
    op.drop_column("studies", "closed_at")
    op.drop_index(
        "ix_triage_classifications_submission_id",
        table_name="triage_classifications",
    )
    op.drop_table("triage_classifications")
