"""Five stages, not six — and the PI's response is reviewed inside Stage 5.

SME round two, item 3 (2026-09-14): "at stage 5, once a determination letter
is issued, the analyst should have the option to close the study, OR to push
through a response from a PI — if an analyst wants VIA to review the
response from the PI, he/she should be able to do that."

Decision D2, made by the product owner the same day: Stage 6 (post-approval)
goes. It was an enum value and a stage row with no package and no routes;
what the SME is asking for lives in Stage 5, which already has the
contingent revision loop. What was missing is the model re-reviewing the
response, and that is what the columns below carry.

**`submission_stages` rows named `post_approval` become `not_applicable`.
None is deleted.** A stage row is history: it says what the product's shape
was when that submission was created. No audit event is written — this
docstring is the record, and `record_event` is not available to a migration.

**`revisions.kind`** — `resubmission` (the analyst summarised the PI's
response in text, the original R6 loop) or `pi_response` (the PI's own
documents, uploaded and reviewed). Existing rows are resubmissions, which is
what they were.

**`documents.revision_id`** — a document uploaded as part of a PI response.
It is a document of the submission like any other (parsed, de-identified,
readable by the same rule), and this column is what says which revision
brought it. Plain column, no FK, the SQLite-ALTER convention of 0016.

**`review_checks.revision_id` / `findings.revision_id`** — a re-review of a
revision writes a new set of check rows and findings, linked to the
revision, and never touches the Stage 4 set. The unique constraint on
`(submission_id, check_id)` — one row per check — was right for Stage 4
and is kept for it as a partial index over `revision_id IS NULL`; a second
unique index over `(revision_id, check_id)` holds the same invariant for
each re-review. The pending-finding partial index is split the same way.

**`stipulations.source_check_id` / `source_finding_id`** — which Stage 4
check and finding a stipulation came from. The drafts always knew
(`DraftStipulationOut.source_check_id`); the stored row did not, so nothing
could walk stipulation → finding → check to decide which checks to re-run.
Nullable: an analyst-typed stipulation has no origin, and gets no proposal.

**`stipulations.proposed_adequacy` (+ `_from_check_id`, `_check_outcome`,
`_at`)** — what the re-review proposes. A proposal, never a mark: `adequacy`
is written only by the analyst through `mark_stipulation_adequacy`, and
`finalize_after_revision` still requires every stipulation adequate.

Revision ID: 0039_five_stages
Revises: 0038_kb_policy_conflicts
Create Date: 2026-09-15
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0039_five_stages"
down_revision = "0038_kb_policy_conflicts"
branch_labels = None
depends_on = None

#: The statement that retires Stage 6. Exposed so a test can run exactly this
#: rather than a paraphrase of it.
RETIRE_POST_APPROVAL_SQL = (
    "UPDATE submission_stages SET applicability = 'not_applicable' "
    "WHERE stage_name = 'post_approval'"
)

_ORIGINAL_ONLY = sa.text("revision_id IS NULL")
_PENDING_ORIGINAL = sa.text("status = 'pending' AND revision_id IS NULL")
_PENDING = sa.text("status = 'pending'")


def upgrade() -> None:
    op.execute(RETIRE_POST_APPROVAL_SQL)

    op.add_column(
        "revisions",
        sa.Column(
            "kind", sa.String(16), nullable=False, server_default="resubmission"
        ),
    )

    op.add_column(
        "documents", sa.Column("revision_id", sa.String(36), nullable=True)
    )
    op.create_index("ix_documents_revision_id", "documents", ["revision_id"])

    # review_checks: the one-row-per-check constraint becomes two indexes.
    with op.batch_alter_table("review_checks") as batch:
        batch.add_column(sa.Column("revision_id", sa.String(36), nullable=True))
        batch.drop_constraint("uq_review_checks_submission_check", type_="unique")
    op.create_index(
        "uq_review_checks_original_check",
        "review_checks",
        ["submission_id", "check_id"],
        unique=True,
        sqlite_where=_ORIGINAL_ONLY,
        postgresql_where=_ORIGINAL_ONLY,
    )
    op.create_index(
        "uq_review_checks_revision_check",
        "review_checks",
        ["revision_id", "check_id"],
        unique=True,
    )

    # findings: the one-pending-finding-per-check index becomes two.
    op.add_column("findings", sa.Column("revision_id", sa.String(36), nullable=True))
    op.drop_index("uq_findings_pending_per_check", table_name="findings")
    op.create_index(
        "uq_findings_pending_per_check",
        "findings",
        ["submission_id", "check_id"],
        unique=True,
        sqlite_where=_PENDING_ORIGINAL,
        postgresql_where=_PENDING_ORIGINAL,
    )
    op.create_index(
        "uq_findings_pending_per_revision_check",
        "findings",
        ["revision_id", "check_id"],
        unique=True,
        sqlite_where=_PENDING,
        postgresql_where=_PENDING,
    )

    for name, col in (
        ("source_check_id", sa.String(64)),
        ("source_finding_id", sa.String(36)),
        ("proposed_adequacy", sa.String(16)),
        ("proposed_from_check_id", sa.String(64)),
        ("proposed_check_outcome", sa.String(32)),
        ("proposed_at", sa.DateTime()),
    ):
        op.add_column("stipulations", sa.Column(name, col, nullable=True))


def downgrade() -> None:
    for name in (
        "proposed_at",
        "proposed_check_outcome",
        "proposed_from_check_id",
        "proposed_adequacy",
        "source_finding_id",
        "source_check_id",
    ):
        op.drop_column("stipulations", name)

    op.drop_index("uq_findings_pending_per_revision_check", table_name="findings")
    op.drop_index("uq_findings_pending_per_check", table_name="findings")
    op.create_index(
        "uq_findings_pending_per_check",
        "findings",
        ["submission_id", "check_id"],
        unique=True,
        sqlite_where=_PENDING,
        postgresql_where=_PENDING,
    )
    op.drop_column("findings", "revision_id")

    op.drop_index("uq_review_checks_revision_check", table_name="review_checks")
    op.drop_index("uq_review_checks_original_check", table_name="review_checks")
    with op.batch_alter_table("review_checks") as batch:
        batch.drop_column("revision_id")
        batch.create_unique_constraint(
            "uq_review_checks_submission_check", ["submission_id", "check_id"]
        )

    op.drop_index("ix_documents_revision_id", table_name="documents")
    op.drop_column("documents", "revision_id")
    op.drop_column("revisions", "kind")
    # The post_approval rows stay not_applicable: the stage has no code to
    # come back to, and a downgrade cannot know which of them were applicable.
