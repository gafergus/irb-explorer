"""studies table + submissions.study_id, kind, parent_submission_id, submitted_at

Create the studies table (v0.3 input layer) and wire submissions to studies via
required study_id foreign key. Add kind (submission type), self-referential
parent_submission_id (for amendment chains), and optional submitted_at timestamp.

Revision ID: 0006_studies_and_submission_fk
Revises: 0005_submission_stages
Create Date: 2026-05-23
"""

from __future__ import annotations

from typing import Union
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_studies_and_submission_fk"
down_revision: Union[str, None] = "0005_submission_stages"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create studies table first (no FK dependencies)
    op.create_table(
        "studies",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("pi_name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    # SQLite requires batch mode to add constraints to existing tables
    with op.batch_alter_table("submissions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("study_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("kind", sa.String(length=24), nullable=True, server_default="initial"))
        batch_op.add_column(sa.Column("parent_submission_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("submitted_at", sa.DateTime(), nullable=True))
        batch_op.create_foreign_key(
            "fk_submissions_study_id",
            "studies",
            ["study_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_submissions_parent_submission_id",
            "submissions",
            ["parent_submission_id"],
            ["id"],
        )
        batch_op.create_index("ix_submissions_study_id", ["study_id"])
        batch_op.create_index("ix_submissions_parent_submission_id", ["parent_submission_id"])


def downgrade() -> None:
    with op.batch_alter_table("submissions", schema=None) as batch_op:
        batch_op.drop_index("ix_submissions_parent_submission_id")
        batch_op.drop_index("ix_submissions_study_id")
        batch_op.drop_constraint("fk_submissions_parent_submission_id", type_="foreignkey")
        batch_op.drop_constraint("fk_submissions_study_id", type_="foreignkey")
        batch_op.drop_column("submitted_at")
        batch_op.drop_column("parent_submission_id")
        batch_op.drop_column("kind")
        batch_op.drop_column("study_id")
    op.drop_table("studies")
