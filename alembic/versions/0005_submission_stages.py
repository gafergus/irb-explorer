"""submission_stages table + backfill

Per design.md §5.13: every submission tracks per-stage applicability so
the audit log distinguishes "evaluated and not applicable" from "didn't
get to it." This migration creates the table and backfills rows for any
existing submissions: intake → applicable, all other stages → pending.

Revision ID: 0005_submission_stages
Revises: 0004_audit_events
Create Date: 2026-04-30
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_submission_stages"
down_revision: Union[str, None] = "0004_audit_events"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_STAGES = (
    "intake",
    "jurisdictional",
    "triage",
    "review",
    "determination",
    "post_approval",
)


def upgrade() -> None:
    op.create_table(
        "submission_stages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("submission_id", sa.String(length=36), nullable=False),
        sa.Column("stage_name", sa.String(length=24), nullable=False),
        sa.Column(
            "applicability",
            sa.String(length=24),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("reason_text", sa.Text(), nullable=True),
        sa.Column("entered_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column(
            "short_circuit_source_event_id", sa.String(length=36), nullable=True
        ),
        sa.ForeignKeyConstraint(["submission_id"], ["submissions.id"]),
        sa.ForeignKeyConstraint(
            ["short_circuit_source_event_id"], ["audit_events.id"]
        ),
        sa.UniqueConstraint(
            "submission_id",
            "stage_name",
            name="uq_submission_stages_submission_stage",
        ),
    )
    op.create_index(
        "ix_submission_stages_submission_id",
        "submission_stages",
        ["submission_id"],
    )

    # Backfill: every existing submission gets one row per stage.
    bind = op.get_bind()
    submissions = bind.execute(sa.text("SELECT id FROM submissions")).fetchall()
    if submissions:
        now = datetime.utcnow()
        rows = []
        for (submission_id,) in submissions:
            for stage in _STAGES:
                rows.append(
                    {
                        "id": str(uuid.uuid4()),
                        "submission_id": submission_id,
                        "stage_name": stage,
                        "applicability": "applicable" if stage == "intake" else "pending",
                        "reason_text": None,
                        "entered_at": now if stage == "intake" else None,
                        "completed_at": None,
                        "short_circuit_source_event_id": None,
                    }
                )
        bind.execute(
            sa.text(
                "INSERT INTO submission_stages "
                "(id, submission_id, stage_name, applicability, reason_text, "
                "entered_at, completed_at, short_circuit_source_event_id) "
                "VALUES "
                "(:id, :submission_id, :stage_name, :applicability, :reason_text, "
                ":entered_at, :completed_at, :short_circuit_source_event_id)"
            ),
            rows,
        )


def downgrade() -> None:
    op.drop_index(
        "ix_submission_stages_submission_id", table_name="submission_stages"
    )
    op.drop_table("submission_stages")
