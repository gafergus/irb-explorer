"""Element-level analyst feedback + the revision history steer-rerun needs.

Two tables:

``element_feedback``
    One append-only row per piece of feedback an analyst gives on one AI-produced
    element. Polymorphic on (element_type, element_id) rather than a column per
    stage: the feedback SHAPE is identical everywhere, unlike the disposition
    shape (a gate decides yes/no/needs_review, triage picks a review type, a
    finding is accepted/modified/rejected) which is exactly why the existing
    ``analyst_*`` columns are per-stage. Feedback is also multi-row-per-element
    (rounds), which a single-row-per-stage column set cannot express.

``element_revisions``
    Snapshots of an element's output across steer-rerun rounds. Revision 0 is
    the original; the live stage row stays single and current so every
    ``one_or_none()`` downstream is untouched.

``element_locator`` is NOT NULL with a "" default on purpose. SQL treats NULLs
as distinct for uniqueness, so a nullable locator would silently defeat both
UNIQUE constraints — two rows with a NULL locator and otherwise identical keys
would both be accepted.

``element_feedback.retention_purged_at`` is not decorative. The sweeper purges
document and LLM blobs on a study-closure clock; analyst prose about a closed
study has no clock at all without this, and would outlive the documents it
describes.

Revision ID: 0020_element_feedback
Revises: 0019_llm_call_context
Create Date: 2026-08-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0020_element_feedback"
down_revision = "0019_llm_call_context"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "element_feedback",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "submission_id",
            sa.String(36),
            sa.ForeignKey("submissions.id"),
            nullable=False,
        ),
        sa.Column("element_type", sa.String(32), nullable=False),
        sa.Column("element_id", sa.String(36), nullable=False),
        sa.Column("element_locator", sa.String(128), nullable=False, server_default=""),
        sa.Column("round", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reason_codes", sa.JSON(), nullable=False),
        # ANALYST PROSE. Product content, local only — same posture as
        # findings.modified_text / determinations.rationale. It never enters
        # the signal stream; there is no schema slot it could occupy.
        sa.Column("feedback_text", sa.Text(), nullable=True),
        sa.Column("feedback_text_sha256", sa.String(64), nullable=True),
        sa.Column("input_mode", sa.String(16), nullable=False, server_default="typed"),
        sa.Column(
            "steer_applied", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column(
            "supersedes_llm_call_id",
            sa.String(36),
            sa.ForeignKey("llm_calls.id"),
            nullable=True,
        ),
        sa.Column(
            "rerun_llm_call_id",
            sa.String(36),
            sa.ForeignKey("llm_calls.id"),
            nullable=True,
        ),
        sa.Column(
            "analyst_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("retention_purged_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint(
            "element_type",
            "element_id",
            "element_locator",
            "round",
            name="uq_element_feedback_round",
        ),
    )
    op.create_index(
        "ix_element_feedback_element",
        "element_feedback",
        ["element_type", "element_id"],
    )
    op.create_index(
        "ix_element_feedback_submission", "element_feedback", ["submission_id"]
    )

    op.create_table(
        "element_revisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "submission_id",
            sa.String(36),
            sa.ForeignKey("submissions.id"),
            nullable=False,
        ),
        sa.Column("element_type", sa.String(32), nullable=False),
        sa.Column("element_id", sa.String(36), nullable=False),
        sa.Column("element_locator", sa.String(128), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False),
        # The full parsed output for this revision, so revision 0 survives a
        # steer-rerun that overwrites the live stage row in place.
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column(
            "llm_call_id", sa.String(36), sa.ForeignKey("llm_calls.id"), nullable=True
        ),
        sa.Column("prompt_id", sa.String(64), nullable=True),
        sa.Column("prompt_version", sa.String(32), nullable=True),
        sa.Column("steer_hash", sa.String(64), nullable=True),
        sa.Column(
            "feedback_id",
            sa.String(36),
            sa.ForeignKey("element_feedback.id"),
            nullable=True,
        ),
        sa.Column(
            "is_current", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "element_type",
            "element_id",
            "element_locator",
            "revision",
            name="uq_element_revisions_revision",
        ),
    )
    op.create_index(
        "ix_element_revisions_current",
        "element_revisions",
        ["element_type", "element_id", "is_current"],
    )
    op.create_index(
        "ix_element_revisions_submission", "element_revisions", ["submission_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_element_revisions_submission", table_name="element_revisions")
    op.drop_index("ix_element_revisions_current", table_name="element_revisions")
    op.drop_table("element_revisions")
    op.drop_index("ix_element_feedback_submission", table_name="element_feedback")
    op.drop_index("ix_element_feedback_element", table_name="element_feedback")
    op.drop_table("element_feedback")
