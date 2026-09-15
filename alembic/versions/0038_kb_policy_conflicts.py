"""Where an institution's own policy contradicts the regulation.

SME round two, item 2 (2026-09-14): "if policies/KB conflict with the regs,
VIA will call out the inconsistencies — perhaps during onboarding as part of
building the KB."

The knowledge base was already fenced as *not regulation*, so a retrieved
passage could not be cited as law. Nothing, though, asked whether the passage
*contradicted* the law. A policy saying greater-than-minimal-risk studies
qualify for expedited review would sit unchallenged and be retrieved into
every check it resembled. This table is what the ingest-time check writes.

**`kb_policy_conflicts`.** One row per (chunk, section, kind) the model
proposed and the citation gateway resolved — a `section_id` that does not
resolve through `corpus.loader` is dropped before it reaches here, the same
rule findings live under. `policy_quote` and `regulation_quote` are verbatim;
`corpus_version` pins which text the regulation quote came from, since a
corpus refresh can change it. `llm_call_id` is the gateway row that proposed
it, so a conflict is traceable to the exact prompt that produced it.

`disposition` is `open` until an administrator decides: `confirmed` keeps the
notice in every retrieval that carries the passage; `dismissed` (with a
reason) removes it. Neither hides the passage — the SME asked for the
inconsistency to be called out, not for the policy to disappear.

`dispositioned_by` + `dispositioned_by_name` are an attribution snapshot with
**no foreign key**, per migration 0031: the decision must still say who made
it after that account is gone.

**`kb_documents.conflict_check_status` / `conflict_check_detail`.** The
check's own status on the document, separate from parse and de-identification
because it fails independently: no embedding pack (`unavailable`), more
chunks than the spend cap allows (`capped`), or a provider failure
(`failed`). Each says why, in `conflict_check_detail`. Existing rows take
`pending`, which is true — nothing has checked them.

No audit event is written here: `record_event` is the only sanctioned writer
and is not available to a migration. Nothing touches `audit_events`, so the
hash chain is unaffected.
"""

import sqlalchemy as sa

from alembic import op

revision = "0038_kb_policy_conflicts"
down_revision = "0037_assignment_and_protocol_number"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kb_policy_conflicts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "kb_chunk_id",
            sa.String(36),
            sa.ForeignKey("kb_chunks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "kb_document_id",
            sa.String(36),
            sa.ForeignKey("kb_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("section_id", sa.String(64), nullable=False),
        # permits_forbidden | forbids_required | misstates
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("policy_quote", sa.Text(), nullable=False),
        sa.Column("regulation_quote", sa.Text(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("llm_call_id", sa.String(36), nullable=True),
        sa.Column("detected_at", sa.DateTime(), nullable=False),
        sa.Column("corpus_version", sa.String(64), nullable=False),
        # open | confirmed | dismissed
        sa.Column(
            "disposition", sa.String(16), nullable=False, server_default="open"
        ),
        # Attribution snapshot, NO FK — see migration 0031.
        sa.Column("dispositioned_by", sa.String(36), nullable=True),
        sa.Column("dispositioned_by_name", sa.String(255), nullable=True),
        sa.Column("dispositioned_at", sa.DateTime(), nullable=True),
        sa.Column("dismissal_reason", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_kb_policy_conflicts_chunk", "kb_policy_conflicts", ["kb_chunk_id"]
    )
    op.create_index(
        "ix_kb_policy_conflicts_document_disposition",
        "kb_policy_conflicts",
        ["kb_document_id", "disposition"],
    )

    with op.batch_alter_table("kb_documents") as batch:
        batch.add_column(
            sa.Column(
                "conflict_check_status",
                sa.String(16),
                nullable=False,
                server_default="pending",
            )
        )
        batch.add_column(
            sa.Column("conflict_check_detail", sa.Text(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("kb_documents") as batch:
        batch.drop_column("conflict_check_detail")
        batch.drop_column("conflict_check_status")
    op.drop_index(
        "ix_kb_policy_conflicts_document_disposition",
        table_name="kb_policy_conflicts",
    )
    op.drop_index("ix_kb_policy_conflicts_chunk", table_name="kb_policy_conflicts")
    op.drop_table("kb_policy_conflicts")
