"""Tag every audit event with the module whose records it describes.

`audit_events` is one table holding IRB Review's protocol work, install-wide
configuration, and — once Consent ships — a second module's records. With no
way to tell them apart, reading the trail was all-or-nothing: the surface was
gated on `require_module_admin(IRB_REVIEW)` (fail-closed and right, because a
Consent-only admin could otherwise export every study the institution had ever
reviewed), which left the system administrator unable to read the log of their
own configuration changes. That was `OPEN-AUDIT-SCOPE`. This column closes it.

**The hash chain is untouched.** `scope` is not in `compute_row_hash`'s
material, so every row written before this migration still recomputes to the
digest it stored. Adding it to the hash would have broken the chain on every
existing install, and there would be no way to tell that from tampering —
which is the one thing the chain exists to say.

**`server_default='install'` does two jobs.** It is what lets SQLite add a NOT
NULL column to a populated table in place, and it is the fail-closed value: an
install-scoped row is readable by a system administrator only, so anything
unclassified ends up over-restricted rather than over-exposed.

**The backfill is not decoration.** Every existing row predates Consent, so
its scope is derivable from its event-type prefix — and without it an upgraded
install wakes up with every row saying `install`, and every module admin opens
a blank audit trail, which looks exactly like a quiet month rather than like a
bug. `backfill_scopes` is a module-level function rather than inline in
`upgrade()` so `tests/audit/test_scope_backfill.py` can import and run it
against a table with real rows in it; the suite migrates an EMPTY database, so
nothing else would ever execute this loop.

The prefix lists below are duplicated from `src/audit/scope.py` on purpose. A
migration is a historical record of what was done on the day it ran, and
importing a table that later changes would silently rewrite history: add
Consent's prefixes to `EVENT_SCOPES` next year and this migration would start
classifying rows differently on an install upgrading late.
`test_the_migration_and_the_live_table_do_not_contradict_each_other` holds the
one direction that matters — a prefix this file calls `irb_review` that
`EVENT_SCOPES` calls `install` is a bug; `EVENT_SCOPES` growing prefixes
afterwards is not.

Revision ID: 0030_audit_event_scope
Revises: 0029_system_admin
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from alembic import op

revision = "0030_audit_event_scope"
down_revision = "0029_system_admin"
branch_labels = None
depends_on = None

#: The literal written for rows no module owns. Spelled out rather than
#: imported for the reason in the module docstring.
_INSTALL = "install"

#: IRB Review's own records, as of 2026-09-04. Everything not listed here
#: keeps the column's `install` default, which is the fail-closed direction.
#:
#: `admin` is here because its only member is `admin.document_restored` — an
#: IRB Review study's document being put back, written by a route mounted on
#: `irb_router`. The prefix name is not the test; the call site is.
_IRB_REVIEW_PREFIXES = (
    "admin",
    "deid",
    "determination",
    "feedback",
    "juris",
    "kb",
    "learning",
    "parse",
    "review",
    "stage",
    "study",
    "triage",
)


def backfill_scopes(connection: Connection) -> int:
    """Set `scope` on every existing row from its event-type prefix.

    Returns the number of rows moved off the `install` default, so a caller
    (and the test) can tell "nothing needed changing" from "the loop did not
    run". One UPDATE per prefix rather than per row: an install with a
    six-figure trail should not pay a round trip per event.

    `LIKE 'prefix.%'` rather than a substring match, so `study` cannot claim
    a hypothetical `studywide.*` — the same first-segment rule
    `scope_for_event_type` applies at write time.
    """
    moved = 0
    for prefix in _IRB_REVIEW_PREFIXES:
        result = connection.execute(
            sa.text(
                "UPDATE audit_events SET scope = :scope "
                "WHERE event_type LIKE :pattern"
            ),
            {"scope": "irb_review", "pattern": f"{prefix}.%"},
        )
        moved += result.rowcount or 0
    return moved


def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column(
            "scope",
            sa.String(32),
            nullable=False,
            server_default=_INSTALL,
        ),
    )
    op.create_index("ix_audit_events_scope", "audit_events", ["scope"])
    backfill_scopes(op.get_bind())


def downgrade() -> None:
    op.drop_index("ix_audit_events_scope", "audit_events")
    op.drop_column("audit_events", "scope")
