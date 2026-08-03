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

import hashlib
import json
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0018_audit_chain"
down_revision = "0017_local_auth"
branch_labels = None
depends_on = None

# --- FROZEN COPY of audit.chain's hashing, as of 2026-08-02 ------------------
#
# Deliberately a copy, NOT an import from audit.chain. A migration must be
# reproducible forever: it has to produce the same bytes on an instance
# migrated today and one migrated in two years, from the same rows. Product
# code is free to evolve — a later change to compute_row_hash (a new hashed
# column, a different separator, a timestamp normalisation tweak) would
# silently change what THIS migration writes, so two instances migrated at
# different times would carry different genesis hashes for identical history.
# That directly undercuts what the backfill is for: certifying the table as of
# migration day.
#
# The copy is pinned; audit.chain may diverge from it. If it does, the chain
# stops verifying rows this migration backfilled, and that is the point — it
# is a real, loud incompatibility that deserves a data migration, not a silent
# reinterpretation of already-certified history.
#
# tests/audit/test_chain_migration.py::
# test_frozen_migration_hash_matches_the_current_compute_row_hash asserts the
# two still agree, so the moment they diverge is visible in CI rather than
# discovered by a failed audit.

_GENESIS_HASH = "0" * 64


def _frozen_canonical_payload(payload: dict | None) -> str:
    return json.dumps(
        payload or {}, sort_keys=True, separators=(",", ":"), default=str
    )


def _frozen_row_hash(
    *,
    prev_hash: str,
    event_id: str,
    timestamp: datetime,
    user_id: str | None,
    user_id_fk: str | None,
    submission_id: str | None,
    event_type: str,
    payload: dict | None,
) -> str:
    stamp = timestamp.replace(tzinfo=None).isoformat(timespec="microseconds")
    material = "\n".join(
        [
            prev_hash,
            event_id,
            stamp,
            user_id or "",
            user_id_fk or "",
            submission_id or "",
            event_type,
            _frozen_canonical_payload(payload),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


# --- end frozen copy ---------------------------------------------------------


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

    prev = _GENESIS_HASH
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
        digest = _frozen_row_hash(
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
