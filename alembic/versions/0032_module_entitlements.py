"""Whether a module is switched on.

**No seed row for anything, including irb_review.** Absence means off, and
the install's first system administrator enables it. A migration that switched
something on would make "enabled" mean "nobody turned it off yet", which is a
different and much weaker fact than the one this table exists to record —
there is no licence key anywhere in this product, so the row IS the commercial
control and what created it matters.

The cost of that is real and is accepted: after this migration a fresh install
has IRB Review disabled, so first-run setup (`auth/local.py::
create_local_admin`, the bootstrap-email path, and the onboarding flow) must
explicitly enable it, or the app ships with nothing mounted. That wiring is a
later task; this migration deliberately does not do it, because doing it here
would be exactly the seed row the paragraph above refuses.

That later task must NOT call `modules.entitlement.set_enabled` directly from
first-run. `set_enabled` is a silent privileged write with no audit event --
deliberate, on this table, because `module.enabled`/`module.disabled` belong
to the activation layer (`modules/activation.py`), which flips this row only
*after* running the module's own migrations, and an event written any earlier
would claim a module went live before the schema behind it existed. Calling
`set_enabled` straight from first-run would flip the commercial control on
with nothing in the audit trail to show it happened. First-run must route
through the activation layer's entry point instead, once it exists, so that
enabling IRB Review on install leaves the same trail enabling it later would.

`enabled_by` carries NO foreign key to `users.id`. Migration 0031 dropped
every such FK across the schema and put a `*_name` attribution snapshot beside
each actor id instead, so that deleting a person stops meaning "destroy the
record of what they did". A new actor column added after 0031 follows 0031.

Revision ID: 0032_module_entitlements
Revises: 0031_attribution_snapshots
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0032_module_entitlements"
down_revision = "0031_attribution_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "module_entitlements",
        sa.Column("module", sa.String(32), primary_key=True),
        sa.Column(
            "enabled", sa.Boolean, nullable=False, server_default=sa.false()
        ),
        sa.Column("version", sa.String(32), nullable=True),
        sa.Column("enabled_by", sa.String(36), nullable=True),
        sa.Column("enabled_by_name", sa.String(255), nullable=True),
        sa.Column("enabled_at", sa.DateTime, nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("module_entitlements")
