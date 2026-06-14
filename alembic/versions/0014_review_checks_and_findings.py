"""Add review_checks + findings tables (Stage 4 review + HITL findings).

One row per (submission, check_id) in review_checks (unique constraint
enforced). The LLM result (outcome, evidence_excerpt, reasoning, confidence,
citation_section_id) is written after the check run; the deterministic
required_docs check writes a row with llm_call_id null.

A failing review_check (fail_major / fail_minor) produces a finding. At MVP
the runner creates at most one PENDING finding per (submission, check); the
partial unique index uq_findings_pending_per_check enforces this while leaving
room for multiple terminal (dispositioned) findings per check (future
multi-finding support). The analyst's HITL disposition lands in
findings.status / modified_text / analyst_* (design.md §3.3 constraint 3).
Per the content-free (B3) posture the §7 `analyst_notes` free-text column is
intentionally omitted.

Revision ID: 0014_review_checks_and_findings
Revises: 0013_triage_and_study_closure
Create Date: 2026-06-13
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014_review_checks_and_findings"
down_revision = "0013_triage_and_study_closure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_checks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "submission_id",
            sa.String(36),
            sa.ForeignKey("submissions.id"),
            nullable=False,
        ),
        sa.Column("check_id", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("evidence_excerpt", sa.Text, nullable=True),
        sa.Column("reasoning", sa.Text, nullable=True),
        sa.Column("confidence", sa.String(8), nullable=True),
        sa.Column("citation_section_id", sa.String(64), nullable=True),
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
        sa.UniqueConstraint(
            "submission_id",
            "check_id",
            name="uq_review_checks_submission_check",
        ),
    )
    op.create_index(
        "ix_review_checks_submission_id",
        "review_checks",
        ["submission_id"],
    )
    op.create_table(
        "findings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "submission_id",
            sa.String(36),
            sa.ForeignKey("submissions.id"),
            nullable=False,
        ),
        sa.Column("check_id", sa.String(64), nullable=False),
        sa.Column(
            "review_check_id",
            sa.String(36),
            sa.ForeignKey("review_checks.id"),
            nullable=False,
        ),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("finding_text", sa.Text, nullable=False),
        sa.Column("evidence_excerpt", sa.Text, nullable=True),
        sa.Column(
            "evidence_doc_id",
            sa.String(36),
            sa.ForeignKey("documents.id"),
            nullable=True,
        ),
        sa.Column("citation_section_id", sa.String(64), nullable=True),
        sa.Column(
            "llm_call_id",
            sa.String(36),
            sa.ForeignKey("llm_calls.id"),
            nullable=True,
        ),
        sa.Column("modified_text", sa.Text, nullable=True),
        sa.Column("analyst_reason_code", sa.String(32), nullable=True),
        sa.Column(
            "analyst_user_id",
            sa.String(36),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
        sa.Column("analyst_decided_at", sa.DateTime, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
    )
    op.create_index(
        "ix_findings_submission_id",
        "findings",
        ["submission_id"],
    )
    # Partial unique index: at most one PENDING finding per (submission,
    # check). Filtered on status = 'pending' so multiple terminal
    # (dispositioned) findings per check remain allowed (future
    # multi-finding support). SQLite + Postgres both support filtered
    # indexes via the *_where dialect kwargs.
    op.create_index(
        "uq_findings_pending_per_check",
        "findings",
        ["submission_id", "check_id"],
        unique=True,
        sqlite_where=sa.text("status = 'pending'"),
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    # findings FKs review_checks — drop findings first
    op.drop_index("uq_findings_pending_per_check", table_name="findings")
    op.drop_index("ix_findings_submission_id", table_name="findings")
    op.drop_table("findings")
    op.drop_index("ix_review_checks_submission_id", table_name="review_checks")
    op.drop_table("review_checks")
