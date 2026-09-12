"""Record when an answer had to be asked for again with more room.

A model that runs out of output budget mid-sentence returns text that is not
valid JSON — indistinguishable, downstream, from a model that answered badly.
So a truncated answer took the malformed-output path and was retried with a
*stricter prompt*, which adds no room. Measured 2026-09-12 across three model
tiers: 8 of 9 strict retries were truncation, and one check failed twice,
wrote no row, and left the review incomplete with the determination gate shut.

The gateway now notices and asks again with a larger budget. This column is so
that fact is visible afterwards: without it the only symptom of a badly tuned
budget is a slightly larger bill.

False for every existing row, which is accurate — nothing escalated before
this existed.

Nothing here touches `audit_events`, so the hash chain is unaffected.
"""

import sqlalchemy as sa

from alembic import op

revision = "0035_max_tokens_escalated"
down_revision = "0034_kb_retrieval_outcome"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "llm_calls",
        sa.Column(
            "max_tokens_escalated",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("llm_calls", "max_tokens_escalated")
