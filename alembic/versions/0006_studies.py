"""v0.3: Study layer + multi-doc intake + widened document kinds.

Revision ID: 0006_studies
Revises: 0005_submission_stages
Create Date: 2026-05-19
"""
from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op

# revision identifiers
revision = "0006_studies"
down_revision = "0005_submission_stages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0. Widen documents.kind from String(16) to String(32) before the UPDATE
    #    below renames "application" → "complete_application" (20 chars).
    #    SQLite doesn't enforce VARCHAR length so this is invisible there,
    #    but Postgres rejects the longer value otherwise. Migration 0007
    #    re-runs this widening defensively for any DB that ran 0006 in its
    #    pre-fix state.
    with op.batch_alter_table("documents") as batch:
        batch.alter_column(
            "kind",
            existing_type=sa.String(16),
            type_=sa.String(32),
            existing_nullable=False,
        )

    # 1. Create studies
    op.create_table(
        "studies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("pi_name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    # 2. Add new columns to submissions (study_id nullable first, then backfill,
    #    then enforce NOT NULL via batch_op)
    with op.batch_alter_table("submissions") as batch:
        batch.add_column(sa.Column("study_id", sa.String(36), nullable=True))
        batch.add_column(
            sa.Column(
                "kind", sa.String(24), nullable=False, server_default="initial"
            )
        )
        batch.add_column(sa.Column("parent_submission_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("submitted_at", sa.DateTime(), nullable=True))

    # 3. Backfill: one Study per existing Submission
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, created_at FROM submissions")).fetchall()
    for row in rows:
        study_id = str(uuid.uuid4())
        created_at = row.created_at or datetime.utcnow().isoformat()
        conn.execute(
            sa.text(
                "INSERT INTO studies (id, title, pi_name, description, status, "
                "created_at, updated_at) VALUES (:id, '(untitled)', '(unknown)', "
                "NULL, 'active', :ca, :ca)"
            ),
            {"id": study_id, "ca": created_at},
        )
        conn.execute(
            sa.text(
                "UPDATE submissions SET study_id = :sid, kind = 'initial', "
                "submitted_at = :sa WHERE id = :id"
            ),
            {"sid": study_id, "sa": created_at, "id": row.id},
        )

    # 4. Rename document kinds (application -> complete_application,
    #    attachment -> other)
    conn.execute(
        sa.text(
            "UPDATE documents SET kind = 'complete_application' "
            "WHERE kind = 'application'"
        )
    )
    conn.execute(
        sa.text("UPDATE documents SET kind = 'other' WHERE kind = 'attachment'")
    )

    # 5. Lock down: study_id NOT NULL + FK + index
    with op.batch_alter_table("submissions") as batch:
        batch.alter_column("study_id", nullable=False)
        batch.create_foreign_key(
            "fk_submissions_study_id", "studies", ["study_id"], ["id"]
        )
        batch.create_foreign_key(
            "fk_submissions_parent_submission_id",
            "submissions",
            ["parent_submission_id"],
            ["id"],
        )
        batch.create_index("ix_submissions_study_id", ["study_id"])
        batch.create_index(
            "ix_submissions_parent_submission_id", ["parent_submission_id"]
        )


def downgrade() -> None:
    # Reverse document kind renames (lossy on broadened kinds)
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE documents SET kind = 'application' "
            "WHERE kind = 'complete_application'"
        )
    )
    conn.execute(
        sa.text(
            "UPDATE documents SET kind = 'attachment' WHERE kind NOT IN "
            "('protocol', 'application')"
        )
    )

    with op.batch_alter_table("submissions") as batch:
        batch.drop_index("ix_submissions_parent_submission_id")
        batch.drop_index("ix_submissions_study_id")
        batch.drop_constraint(
            "fk_submissions_parent_submission_id", type_="foreignkey"
        )
        batch.drop_constraint("fk_submissions_study_id", type_="foreignkey")
        batch.drop_column("submitted_at")
        batch.drop_column("parent_submission_id")
        batch.drop_column("kind")
        batch.drop_column("study_id")

    op.drop_table("studies")
