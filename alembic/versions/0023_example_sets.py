"""The learning loop: analyst corrections → SME-reviewed calibration examples.

    element_feedback (raw)  →  example_candidates (review queue)  →  example_sets

Three tables, and one property that justifies most of their shape.

``example_candidates.situation`` / ``correct_behavior`` are prose that, once
promoted, is injected into **every future prompt for that check**. That makes
promotion the single point in the system where one submission's local record
crosses into all future ones. So:

- Nothing is promoted automatically. A candidate is created by an explicit act
  and approved by a second one.
- Promotion runs the text through the full de-identification pipeline and
  BLOCKS on ``needs_human_review``. The stored text is the redacted text.
  ``phi_gate_passed`` records that this happened, so a set can never be
  published from unverified prose.

``example_sets.rendered_block`` is FROZEN at publish, for the same reason
migration 0018 froze its hashing: if the renderer changes later, an old
``llm_calls.example_set_hash`` would no longer correspond to reproducible text
and the audit claim would quietly become false. The hash is over the frozen
text, not over the candidates.

Revision ID: 0023_example_sets
Revises: 0022_widen_review_outcome
Create Date: 2026-08-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0023_example_sets"
down_revision = "0022_widen_review_outcome"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "example_candidates",
        sa.Column("id", sa.String(36), primary_key=True),
        # NULL ⇒ hand-authored by a reviewer rather than derived from feedback.
        sa.Column(
            "source_feedback_id",
            sa.String(36),
            sa.ForeignKey("element_feedback.id"),
            nullable=True,
        ),
        sa.Column("check_id", sa.String(64), nullable=True),
        sa.Column("element_type", sa.String(32), nullable=False),
        # false_positive | false_negative | severity | style | kb_gap
        sa.Column("kind", sa.String(24), nullable=False),
        # Prose. De-identified at promotion, never before — see the PHI gate.
        sa.Column("situation", sa.Text(), nullable=False),
        sa.Column("correct_behavior", sa.Text(), nullable=False),
        # pending | approved | rejected | superseded
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column(
            "phi_gate_passed", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("phi_gate_note", sa.Text(), nullable=True),
        sa.Column(
            "reviewed_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True
        ),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("review_reason_code", sa.String(32), nullable=True),
        sa.Column("promoted_to", sa.String(16), nullable=True),
        sa.Column("promoted_ref_id", sa.String(36), nullable=True),
        sa.Column(
            "created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_example_candidates_status", "example_candidates", ["status", "check_id"]
    )

    op.create_table(
        "example_sets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("check_id", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        # The exact text injected into the prompt, frozen at publish.
        sa.Column("rendered_block", sa.Text(), nullable=False),
        sa.Column("example_count", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "published_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True
        ),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("check_id", "version", name="uq_example_sets_version"),
    )
    op.create_index("ix_example_sets_active", "example_sets", ["check_id", "active"])

    op.create_table(
        "example_set_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "example_set_id",
            sa.String(36),
            sa.ForeignKey("example_sets.id"),
            nullable=False,
        ),
        sa.Column(
            "candidate_id",
            sa.String(36),
            sa.ForeignKey("example_candidates.id"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.UniqueConstraint("example_set_id", "seq", name="uq_example_set_members_seq"),
    )
    op.create_index(
        "ix_example_set_members_set", "example_set_members", ["example_set_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_example_set_members_set", table_name="example_set_members")
    op.drop_table("example_set_members")
    op.drop_index("ix_example_sets_active", table_name="example_sets")
    op.drop_table("example_sets")
    op.drop_index("ix_example_candidates_status", table_name="example_candidates")
    op.drop_table("example_candidates")
