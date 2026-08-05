"""Per-call context provenance on llm_calls.

Six nullable columns recording *what else* was in the prompt beyond the pinned
regulation sections that ``sections_referenced`` already covers:

- ``kb_chunks_referenced`` — institution knowledge-base chunks retrieved for
  this call (mirrors ``sections_referenced``; chunk id + content hash + score).
- ``steer_hash`` / ``steer_round`` — analyst steer applied on a re-run.
- ``example_set_version`` / ``example_set_hash`` — the institution calibration
  example set injected.
- ``house_style_version`` — the house-voice block in force.

All six are additive and nullable. The full text of every one of these is
already inside the input blob at ``{STORAGE_DIR}/llm/{input_hash}.txt``; these
columns exist so a reviewer can correlate without reading blobs, and so that
retention purging a blob does not destroy the linkage.

One column per audit fact, matching the table's existing ``input_hash`` /
``output_hash`` / ``sections_referenced`` style, rather than a single JSON
manifest — a manifest is unqueryable and hides new facts from review.

No backfill: pre-existing rows correctly carry NULL, meaning "none of this
existed when the call was made".

Revision ID: 0019_llm_call_context
Revises: 0018_audit_chain
Create Date: 2026-08-03
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0019_llm_call_context"
down_revision = "0018_audit_chain"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("kb_chunks_referenced", sa.JSON()),
    ("steer_hash", sa.String(64)),
    ("steer_round", sa.Integer()),
    ("example_set_version", sa.String(32)),
    ("example_set_hash", sa.String(64)),
    ("house_style_version", sa.String(32)),
)


def upgrade() -> None:
    with op.batch_alter_table("llm_calls") as batch:
        for name, type_ in _COLUMNS:
            batch.add_column(sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("llm_calls") as batch:
        for name, _ in reversed(_COLUMNS):
            batch.drop_column(name)
