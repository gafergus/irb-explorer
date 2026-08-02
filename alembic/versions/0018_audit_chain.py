"""Tamper-evidence hash chain over audit_events.

Adds seq/prev_hash/row_hash, the singleton audit_chain_head row, and backfills
the existing rows in (timestamp, id) order.

The backfill certifies the table AS OF MIGRATION DAY and nothing earlier — a
chain cannot speak to history that predates it.

Revision ID: 0018_audit_chain
Revises: 0017_local_auth
Create Date: 2026-08-02
"""
from __future__ import annotations

import json
from datetime import datetime

import sqlalchemy as sa
from alembic import op

from audit.chain import GENESIS_HASH, compute_row_hash

revision = "0018_audit_chain"
down_revision = "0017_local_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("audit_events") as batch_op:
        batch_op.add_column(sa.Column("seq", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("prev_hash", sa.String(64), nullable=True))
        batch_op.add_column(sa.Column("row_hash", sa.String(64), nullable=True))
    op.create_index("ix_audit_events_seq", "audit_events", ["seq"], unique=True)
    op.create_index("ix_audit_events_row_hash", "audit_events", ["row_hash"])

    op.create_table(
        "audit_chain_head",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("head_hash", sa.String(64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT id, timestamp, user_id, user_id_fk, submission_id, "
            "event_type, payload FROM audit_events ORDER BY timestamp, id"
        )
    ).fetchall()

    prev = GENESIS_HASH
    seq = 0
    for row in rows:
        seq += 1
        # SQLite hands back JSON columns as strings and DATETIME as strings;
        # Postgres returns parsed values. Normalise both so the backfill hash
        # matches what compute_row_hash will produce at read time.
        payload = row.payload
        if isinstance(payload, str):
            payload = json.loads(payload) if payload else {}
        timestamp = row.timestamp
        if isinstance(timestamp, str):
            timestamp = datetime.fromisoformat(timestamp)
        digest = compute_row_hash(
            prev_hash=prev,
            event_id=row.id,
            timestamp=timestamp,
            user_id=row.user_id,
            user_id_fk=row.user_id_fk,
            submission_id=row.submission_id,
            event_type=row.event_type,
            payload=payload,
        )
        conn.execute(
            sa.text(
                "UPDATE audit_events SET seq=:seq, prev_hash=:prev, row_hash=:row "
                "WHERE id=:id"
            ),
            {"seq": seq, "prev": prev, "row": digest, "id": row.id},
        )
        prev = digest

    conn.execute(
        sa.text(
            "INSERT INTO audit_chain_head (id, head_hash, seq, updated_at) "
            "VALUES (1, :head, :seq, CURRENT_TIMESTAMP)"
        ),
        {"head": prev, "seq": seq},
    )


def downgrade() -> None:
    op.drop_table("audit_chain_head")
    op.drop_index("ix_audit_events_row_hash", table_name="audit_events")
    op.drop_index("ix_audit_events_seq", table_name="audit_events")
    with op.batch_alter_table("audit_events") as batch_op:
        batch_op.drop_column("row_hash")
        batch_op.drop_column("prev_hash")
        batch_op.drop_column("seq")
