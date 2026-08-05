"""Widen review_checks.outcome — it could not hold its own vocabulary.

``review_checks.outcome`` carries TWO vocabularies (the DUAL VOCABULARY note on
the model): the per-check ``ReviewOutcome`` enum, and the deterministic
required-docs outcomes. The longest value it must hold is
``missing_conditional`` at 19 characters. The column was ``VARCHAR(16)``.

This never failed on SQLite because SQLite does not enforce VARCHAR lengths —
it stores whatever you give it. On Postgres the same write raises
``StringDataRightTruncation``, which means **every review run for a submission
missing a conditional document would have failed outright** on a Postgres
deployment. That is the common case, not an edge case.

Found on 2026-08-04 by running the test suite against Postgres for the first
time: 63 failures, all this one bug.

Widened to 32 rather than 19 so the next value added to either vocabulary does
not need a migration. ``jurisdictional_checks.result`` and
``triage_classifications.*`` were checked against their own enums at the same
time and are correctly sized.

Revision ID: 0022_widen_review_outcome
Revises: 0021_institution_kb
Create Date: 2026-08-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0022_widen_review_outcome"
down_revision = "0021_institution_kb"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("review_checks") as batch:
        batch.alter_column(
            "outcome",
            existing_type=sa.String(16),
            type_=sa.String(32),
            existing_nullable=False,
        )


def downgrade() -> None:
    # Lossy on Postgres if any row holds a value longer than 16 characters —
    # which is precisely the situation this migration exists to permit.
    with op.batch_alter_table("review_checks") as batch:
        batch.alter_column(
            "outcome",
            existing_type=sa.String(32),
            type_=sa.String(16),
            existing_nullable=False,
        )
