"""Add the Contingent PI-revision loop (Stage 5 / R6 phase 2).

- ``determinations.revision_cycle`` — bumped each PI resubmission.
- ``stipulations.adequacy`` (+ decided_at / by) — the analyst's adequate /
  inadequate call on the PI's response, per stipulation.
- ``revisions`` table — one row per PI resubmission (cycle + response text).

Revision ID: 0016_revision_loop
Revises: 0015_determinations_and_letters
Create Date: 2026-07-11
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016_revision_loop"
down_revision = "0015_determinations_and_letters"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "determinations",
        sa.Column("revision_cycle", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("stipulations", sa.Column("adequacy", sa.String(16), nullable=True))
    op.add_column(
        "stipulations", sa.Column("adequacy_decided_at", sa.DateTime(), nullable=True)
    )
    # No inline FK: SQLite cannot ADD a column with a constraint via ALTER.
    # The model declares the users.id relationship; the DB column stays plain
    # (consistent with SQLite's constraint handling).
    op.add_column("stipulations", sa.Column("adequacy_by", sa.String(36), nullable=True))
    op.create_table(
        "revisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "determination_id",
            sa.String(36),
            sa.ForeignKey("determinations.id"),
            nullable=False,
        ),
        sa.Column("cycle", sa.Integer(), nullable=False),
        sa.Column("pi_response", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_revisions_determination_id", "revisions", ["determination_id"])


def downgrade() -> None:
    op.drop_index("ix_revisions_determination_id", "revisions")
    op.drop_table("revisions")
    op.drop_column("stipulations", "adequacy_by")
    op.drop_column("stipulations", "adequacy_decided_at")
    op.drop_column("stipulations", "adequacy")
    op.drop_column("determinations", "revision_cycle")
