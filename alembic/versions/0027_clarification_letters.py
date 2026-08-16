"""Let the analyst send the clarification, not just record it.

`needs_pi_clarification` could hold the question (migration 0025) but there
was no way to ask it. The analyst wrote what they wanted to know and the
submission sat there.

This is the second half of that: a letter to the PI carrying the open
questions. Deliberately its own table rather than a `determination_letters`
row — that table's `determination_id` is NOT NULL, and a clarification letter
has no determination behind it precisely because that is the point. Nothing
has been determined; the analyst is asking a question so that something can
be. Forcing it into the determination table would have meant inventing a
determination to hang it on, and a letter that implies the Board concluded
something it has not is the one thing this letter must never do.

Revision ID: 0027_clarification_letters
Revises: 0026_document_removal
Create Date: 2026-08-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0027_clarification_letters"
down_revision = "0026_document_removal"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "clarification_letters",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "submission_id",
            sa.String(36),
            sa.ForeignKey("submissions.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("template_id", sa.String(64), nullable=False),
        sa.Column("rendered_markdown", sa.Text(), nullable=False),
        sa.Column("token_values", sa.JSON(), nullable=False),
        # Which findings the letter asks about, so a reader can tie each
        # question back to the check it came from without re-deriving it.
        sa.Column("finding_ids", sa.JSON(), nullable=False),
        # Null ⇒ draft. Same rule as every other letter in this system: no
        # code path exports one before an analyst confirms it.
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("confirmed_by", sa.String(36), nullable=True),
        sa.Column("blob_ref", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("clarification_letters")
