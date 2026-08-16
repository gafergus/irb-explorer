"""Archive a study: hide it from the list, reversibly.

Deliberately a NEW column rather than a reuse of ``closed_at``. Closing a
study is a regulatory act — it anchors the retention clock (SME ask G4:
"retain 3 years after the study closes", 45 CFR 46.115(b)) and the sweeper
starts tombstoning documents from it. Archiving is housekeeping. Sharing one
column would mean an analyst tidying a long list quietly started a countdown
to deleting evidence.

Revision ID: 0024_study_archive
Revises: 0023_example_sets
Create Date: 2026-08-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0024_study_archive"
down_revision = "0023_example_sets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("studies", sa.Column("archived_at", sa.DateTime(), nullable=True))
    # The studies list filters on this on every load; without the index that
    # is a full scan once a site has a few thousand studies.
    op.create_index("ix_studies_archived_at", "studies", ["archived_at"])


def downgrade() -> None:
    op.drop_index("ix_studies_archived_at", table_name="studies")
    op.drop_column("studies", "archived_at")