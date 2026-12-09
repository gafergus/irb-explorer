"""Keep IRB Review switched on for an install that was already using it.

Migration 0032 made entitlement explicit, and **absence of a row means OFF**.
That is right for a fresh install — nobody should be handed a product they did
not buy — and wrong for an install that already existed, because every path
that switches IRB Review on fires when a user is *created* or bootstrap-
promoted (`modules.activation.ensure_first_run_entitlement`, four call sites).
An install that already has an administrator passes none of them.

Found on a real machine 2026-09-13: a database at migration 0027 with one user
and three studies upgraded cleanly, gained an empty `module_entitlements`
table, and came up with `registry.active() == []`. The admin surface mounted,
because it belongs to no module; the product did not. `/api/studies` no longer
existed, so requests fell through to the SPA static mount, which serves GET and
refuses everything else — a **405** on creating a study, and a study list
quietly receiving HTML instead of JSON.

The rule: an install that holds IRB Review's own data was using IRB Review, and
an upgrade must not take it away. A database with no users and no studies is a
genuinely new install and is left alone, so first run still decides.

Deliberately narrow. It entitles the baseline module only — Consent ships in
the same release and stays off, because shipping code has never been what
decides whether a module runs.

No audit event is written. `record_event` is the only sanctioned writer and it
is not available to a migration; the migration itself is the record, and the
row is marked so nobody mistakes it for a person's decision.
"""

import sqlalchemy as sa

from alembic import op

revision = "0036_entitle_existing_installs"
down_revision = "0035_max_tokens_escalated"
branch_labels = None
depends_on = None

#: Exported so a test can exercise exactly what the migration runs, rather than
#: a paraphrase of it.
BACKFILL_SQL = """
INSERT INTO module_entitlements
    (module, enabled, enabled_by, enabled_by_name, enabled_at, updated_at)
SELECT 'irb_review', TRUE, NULL,
       'upgrade from a pre-module install',
       CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
WHERE NOT EXISTS (
        SELECT 1 FROM module_entitlements WHERE module = 'irb_review'
      )
  AND (EXISTS (SELECT 1 FROM users) OR EXISTS (SELECT 1 FROM studies))
"""


def upgrade() -> None:
    op.execute(sa.text(BACKFILL_SQL))


def downgrade() -> None:
    # Nothing. Removing an entitlement would switch a working install off, and
    # a downgrade is not a reason to take somebody's product away.
    pass
