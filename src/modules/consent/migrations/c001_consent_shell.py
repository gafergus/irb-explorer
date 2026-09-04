"""consent_documents — one table, so the seam is genuinely exercised.

Deliberately minimal. The Consent product's real schema waits for the documents
that are coming; guessing it here would produce a migration that later has to
be undone on installs that already ran it.

**No foreign key to `users.id`.** The plan for this task asked for one on
`created_by`. The tree overrules it: migration 0031 dropped every actor FK in
the schema, because all three things an FK can do on delete are wrong for
attribution — RESTRICT refuses to delete the person, CASCADE destroys the
record of what they did, SET NULL erases who did it. A module records an actor
the way core does: the id, plus the display name `attribution.actor_display_name`
resolved for it at write time. `created_by_name` is that snapshot.

`consent_` is not decoration. Every table a module owns carries its module's id
as a prefix, so two modules cannot collide and a core migration touching a
module's table is visible by name. `tests/modules/test_structural_rails.py`
enforces it.

Revision ID: c001
Revises:
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "consent_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("title", sa.String(500), nullable=False),
        # A module may name a core row. It may not join to one — see the
        # module docstring.
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_by_name", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    """For a maintainer with a shell, and for nothing the product calls.

    There is no `downgrade_module`, and neither `deactivate` nor `uninstall`
    drops a table: a module switched back on must find its data where it left
    it, and data a determination relied on keeps its evidence.
    """
    op.drop_table("consent_documents")
