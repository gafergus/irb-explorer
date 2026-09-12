"""Record WHY a call got no institutional context.

`kb_chunks_referenced` being NULL meant four different things and could not
tell you which: retrieval was switched off, the knowledge base could not run,
it ran and found nothing above the score floor, or the column predates
migration 0019. The second of those is a misconfiguration somebody has to go
and fix, and it looked exactly like the third.

That silence cost two measurements. The embedding pack resolved under the
pre-rename data directory (fixed in 49061ec), and separately a pack present on
disk but absent from `sys.path` -- where `embedding_capability()` checks the
filesystem, answers "Ready.", and `embed_texts` then raises. Both produced an
empty knowledge base, no error, and a review that reported success.

NULL stays meaningful and stays the default: rows written before this
migration genuinely do not record an outcome, and backfilling a guess would
be worse than the gap.

Nothing here touches `audit_events`, so the hash chain is unaffected.
"""

import sqlalchemy as sa

from alembic import op

revision = "0034_kb_retrieval_outcome"
down_revision = "0033_llm_call_cache"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "llm_calls",
        sa.Column("kb_retrieval_outcome", sa.String(16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("llm_calls", "kb_retrieval_outcome")
