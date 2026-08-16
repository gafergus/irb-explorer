"""Let an analyst remove a document without destroying it.

There was no way to take a document off a study. A misfiled upload, a
superseded consent form, a document attached to the wrong submission — all of
it stayed, and stayed in front of the model.

Deletion was not the answer. A document that was in front of the model when a
finding was made is part of why that finding says what it says, and the audit
trail is worth nothing if the evidence behind it can be made to disappear. So
removal is a soft state: the document leaves the analyst's view and leaves the
text the model reads, and an admin can still see it and put it back.

Revision ID: 0026_document_removal
Revises: 0025_finding_clarification
Create Date: 2026-08-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0026_document_removal"
down_revision = "0025_finding_clarification"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable and indexed: every read path filters on `removed_at IS NULL`,
    # which is the whole table for every existing row.
    op.add_column(
        "documents", sa.Column("removed_at", sa.DateTime(), nullable=True)
    )
    op.add_column(
        "documents",
        sa.Column("removed_by_user_id", sa.String(36), nullable=True),
    )
    # Why, not just when. An admin deciding whether to restore a document is
    # otherwise reading a timestamp and guessing.
    op.add_column(
        "documents", sa.Column("removed_reason", sa.Text(), nullable=True)
    )
    op.create_index(
        "ix_documents_removed_at", "documents", ["removed_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_documents_removed_at", table_name="documents")
    op.drop_column("documents", "removed_reason")
    op.drop_column("documents", "removed_by_user_id")
    op.drop_column("documents", "removed_at")
