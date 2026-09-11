"""Record how each LLM call was answered: fresh, from cache, or forced.

Determinism is the point. The same submission text, the same prompt version,
the same pinned corpus and the same model produce the same ``input_hash`` --
the gateway already hashes the whole rendered prompt -- so the same review can
now return the recorded answer instead of asking the model again and hoping.

Temperature 0 is not enough for that on its own and never was: greedy decoding
removes the randomness we control, but the logits are not bit-identical run to
run on hosted inference, and the Messages API exposes no seed. The cache is
what makes "same text in, same answer out" a property rather than a tendency.

Two columns, because "was a model actually asked?" is a question an auditor
will have and a token count cannot answer:

* ``cache_status`` -- ``miss`` (a real call), ``hit`` (answered from a prior
  call, no provider request made, no tokens spent) or ``bypass`` (a prior
  answer existed and a person deliberately asked for a fresh one).
* ``cache_source_call_id`` -- the call that was reused, or on a bypass the one
  that was overridden. Not a ForeignKey, for the reason recorded in
  `src/attribution.py`: an FK is a standing claim the row still exists, and
  retention purges these on schedule.

Existing rows are backfilled to ``miss``. That is accurate: every call made
before this migration did reach a provider.

Nothing here touches `audit_events`, so the hash chain is unaffected.
"""

import sqlalchemy as sa

from alembic import op

revision = "0033_llm_call_cache"
down_revision = "0032_module_entitlements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "llm_calls",
        sa.Column(
            "cache_status",
            sa.String(8),
            nullable=False,
            server_default="miss",
        ),
    )
    op.add_column(
        "llm_calls",
        sa.Column("cache_source_call_id", sa.String(36), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("llm_calls", "cache_source_call_id")
    op.drop_column("llm_calls", "cache_status")
