"""Let a finding carry the question the analyst wants to ask the PI.

`needs_pi_clarification` existed as a status with nowhere to record what the
clarification actually was, and no way to send it. It left the check
unresolved — blocking review completion and the determination — so choosing it
trapped the submission.

Revision ID: 0025_finding_clarification
Revises: 0024_study_archive
Create Date: 2026-08-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0025_finding_clarification"
down_revision = "0024_study_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "findings", sa.Column("clarification_request", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("findings", "clarification_request")
