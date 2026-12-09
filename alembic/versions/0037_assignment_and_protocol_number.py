"""Who is working a submission, and the number the IRB office knows a study by.

SME round two, item 4 (2026-09-14): "the audit page is useless right now."
What an IRB office actually looks at every morning is a queue — every open
submission, who has it, what stage it is at, and how long it has sat there.
Two facts that queue needs were not in the schema.

**`submissions.assigned_at`.** The assignee columns already existed:
`analyst_id`, `analyst_user_id_fk` and `analyst_user_name` were created by
the intake work and given their attribution snapshot by migration 0031, and
nothing in `src/` ever wrote them. They ARE the assignee — this migration
does not add a parallel set. What it adds is WHEN: an assignment is a
handover, and "assigned to Dana" without a date cannot answer "how long has
Dana had it". Nullable, because an unassigned submission has no such moment.

**`studies.protocol_number`.** The institution's own identifier for a study
— what IRB staff say to each other and what appears on every letter that
leaves the office. Nullable because every existing study has none and
nothing can invent one; indexed because it is what a person types when they
are looking for a study. String(64) rather than an integer, since
institutions number studies as `IRB-2026-0412`, `STUDY00004123` and worse.

No audit event is written: `record_event` is the only sanctioned writer and
is not available to a migration. Nothing here touches `audit_events`, so the
hash chain is unaffected.
"""

import sqlalchemy as sa

from alembic import op

revision = "0037_assignment_and_protocol_number"
down_revision = "0036_entitle_existing_installs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Alembic creates `alembic_version.version_num` as VARCHAR(32) and this
    # revision's id is 35 characters. SQLite does not enforce the length;
    # Postgres does, and refuses to stamp this revision once its DDL has run.
    # Widen the column first, on the dialect that enforces it. The id itself
    # cannot be shortened: SQLite installs already carry it.
    if op.get_bind().dialect.name == "postgresql":
        op.alter_column(
            "alembic_version",
            "version_num",
            type_=sa.String(128),
            existing_type=sa.String(32),
            existing_nullable=False,
        )

    op.add_column(
        "submissions",
        sa.Column("assigned_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "studies",
        sa.Column("protocol_number", sa.String(64), nullable=True),
    )
    op.create_index(
        "ix_studies_protocol_number", "studies", ["protocol_number"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_studies_protocol_number", table_name="studies")
    op.drop_column("studies", "protocol_number")
    op.drop_column("submissions", "assigned_at")
