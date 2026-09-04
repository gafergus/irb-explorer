"""Attribution snapshots: keep the record of what someone did after they are gone.

Fourteen foreign keys to ``users.id``, spread over thirteen tables, named an
actor and nothing else (plus three columns that already held a ``users.id``
with no constraint on it — see below, seventeen actor columns in all). That
made three things true at once, and only the first was intended:

1. A row could always be joined back to a live user.
2. **A user could never be deleted.** ``desktop/main.py::_reset_admin`` -- the
   documented forgotten-password recovery -- raised ``IntegrityError`` on any
   install where the admin had actually used the app, and there was no
   per-user delete anywhere in the product for the same reason. A person could
   be demoted, never removed.
3. Had any of those FKs cascaded or set null instead, deleting a person would
   have destroyed or blanked the record of the reviews they performed.

The product owner's decision: snapshot the acting identity onto the record at
write time -- id AND display name -- rather than relying on a live foreign
key. This migration adds the ``*_name`` half beside each actor id, backfills
it from the ``users`` rows that exist today, and drops the foreign key from
the id half.

**Why drop the constraint rather than ``ON DELETE SET NULL``.** All three
things an FK can do on delete are wrong here: RESTRICT is the bug; CASCADE
deletes findings and determinations; SET NULL keeps the row but erases who
made it, which is the same loss the snapshot exists to prevent. The id must
survive the account, and no foreign key permits that -- an FK *is* the standing
claim that the referenced row still exists. So the pair (id, name) is the
record, and the join to ``users`` becomes a convenience that may return
nothing.

**Four FKs to ``users.id`` deliberately stay**: ``user_sessions.user_id``,
``user_module_roles.user_id``, ``system_admins.user_id`` and
``super_admin_grants.user_id``. Those are not attribution -- each row IS a
live access grant, and access must not outlive the person. Deleting a user
deletes them (explicitly, in ``_reset_admin``); the constraint staying put is
what stops a delete from leaving access behind by accident.

Three columns here never had an FK but already held a ``users.id``
(``stipulations.adequacy_by``, ``documents.removed_by_user_id``,
``clarification_letters.confirmed_by``). They get the same snapshot: the rule
is "an actor column carries a name", not "an actor column that happened to be
declared with a ForeignKey carries a name".

The backfill can only record what is knowable now. A row whose actor was
already deleted, or was never set, keeps a null name -- readers fall back to
the live row and then to nothing (``attribution.py::attributed_name``).

**``audit_events`` gets the column and NOT the backfill.** See
:data:`_BACKFILL_EXCLUDED`. Writing a name onto an already-hashed audit row
changes the material its stored ``row_hash`` was computed over, and the whole
table stops verifying.

Revision ID: 0031_attribution_snapshots
Revises: 0030_audit_event_scope
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from alembic import op

revision = "0031_attribution_snapshots"
down_revision = "0030_audit_event_scope"
branch_labels = None
depends_on = None

#: (table, actor id column, snapshot name column, whether the id column had an
#: FK to users.id that this migration drops).
ACTOR_COLUMNS: list[tuple[str, str, str, bool]] = [
    ("submissions", "analyst_user_id_fk", "analyst_user_name", True),
    ("audit_events", "user_id_fk", "user_name", True),
    ("jurisdictional_checks", "analyst_user_id", "analyst_user_name", True),
    ("triage_classifications", "analyst_user_id", "analyst_user_name", True),
    ("findings", "analyst_user_id", "analyst_user_name", True),
    ("determinations", "decided_by", "decided_by_name", True),
    ("element_feedback", "analyst_user_id", "analyst_user_name", True),
    ("kb_documents", "uploaded_by", "uploaded_by_name", True),
    ("example_candidates", "reviewed_by", "reviewed_by_name", True),
    ("example_candidates", "created_by", "created_by_name", True),
    ("example_sets", "published_by", "published_by_name", True),
    ("user_module_roles", "granted_by", "granted_by_name", True),
    ("system_admins", "granted_by", "granted_by_name", True),
    ("super_admin_grants", "granted_by", "granted_by_name", True),
    ("stipulations", "adequacy_by", "adequacy_by_name", False),
    ("documents", "removed_by_user_id", "removed_by_name", False),
    ("clarification_letters", "confirmed_by", "confirmed_by_name", False),
]

#: Tables that get the ``*_name`` column but MUST NOT have it backfilled.
#:
#: ``audit_events`` rows are hash-chained. ``audit/chain.py::compute_row_hash``
#: appends ``user_name`` to the hashed material whenever it is truthy, so
#: setting it on a row whose ``row_hash`` was computed WITHOUT it changes that
#: row's material after the fact: ``verify_chain`` recomputes a different
#: digest, reports ``ok=False`` at the first pre-0031 row, and every export
#: from then on carries a manifest witnessing a broken chain. Nothing
#: distinguishes that from tampering, which is the one thing the chain exists
#: to tell apart.
#:
#: The cost of skipping is small and recoverable: a pre-0031 audit row keeps a
#: null ``user_name`` and readers fall back to the live ``users`` row
#: (``attribution.py::attributed_name``), exactly as they do for any row whose
#: actor could not be resolved. Every row written after this migration carries
#: its name INSIDE the hash, where blanking or rewriting it is detected.
#:
#: The alternative -- dropping ``user_name`` from the hashed material -- would
#: buy a backfill at the price of leaving the attribution unprotected, which
#: is the worse trade: an unverified name on an audit row is exactly the field
#: someone rewriting history would want to change.
#:
#: Pinned by ``tests/audit/test_chain_migration.py::
#: test_0031_does_not_break_the_chain_on_a_populated_table``.
_BACKFILL_EXCLUDED = frozenset({"audit_events"})

#: Same precedence as ``attribution.py::display_name_of``, in SQL, so a
#: backfilled row and a freshly written one say the same thing.
_NAME_EXPR = (
    "COALESCE("
    "NULLIF(TRIM(u.display_name), ''), "
    "NULLIF(TRIM(u.username), ''), "
    "NULLIF(TRIM(u.email), ''), "
    "u.id)"
)

#: Lets batch mode name the unnamed reflected FKs so they can be dropped.
_NAMING = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}


def _pg_fk_name(conn: Connection, table: str, column: str) -> str | None:
    """The real constraint name Postgres gave this FK, or None if there is none.

    Batch mode does not recreate tables outside SQLite, so on Postgres the
    constraint has to be dropped by its actual name -- which alembic generated
    when the table was created and never wrote down anywhere we can read.
    """
    return conn.scalar(
        sa.text(
            "SELECT con.conname FROM pg_constraint con "
            "JOIN pg_class rel ON rel.oid = con.conrelid "
            "JOIN pg_attribute att ON att.attrelid = rel.oid "
            "AND att.attnum = ANY(con.conkey) "
            "WHERE con.contype = 'f' AND rel.relname = :t AND att.attname = :c "
            "LIMIT 1"
        ),
        {"t": table, "c": column},
    )


def _by_table() -> dict[str, list[tuple[str, str, bool]]]:
    grouped: dict[str, list[tuple[str, str, bool]]] = {}
    for table, id_col, name_col, had_fk in ACTOR_COLUMNS:
        grouped.setdefault(table, []).append((id_col, name_col, had_fk))
    return grouped


def upgrade() -> None:
    conn = op.get_bind()
    sqlite = conn.dialect.name == "sqlite"

    for table, columns in _by_table().items():
        if sqlite:
            # One recreate per table: the columns are added and the
            # constraints dropped together, because on SQLite each of those
            # is a full table copy on its own.
            with op.batch_alter_table(table, naming_convention=_NAMING) as batch:
                for _id_col, name_col, _had_fk in columns:
                    batch.add_column(sa.Column(name_col, sa.String(255), nullable=True))
                for id_col, _name_col, had_fk in columns:
                    if had_fk:
                        batch.drop_constraint(
                            f"fk_{table}_{id_col}_users", type_="foreignkey"
                        )
        else:
            for _id_col, name_col, _had_fk in columns:
                op.add_column(table, sa.Column(name_col, sa.String(255), nullable=True))
            for id_col, _name_col, had_fk in columns:
                if not had_fk:
                    continue
                name = _pg_fk_name(conn, table, id_col)
                if name:
                    op.drop_constraint(name, table, type_="foreignkey")

    for table, id_col, name_col, _had_fk in ACTOR_COLUMNS:
        if table in _BACKFILL_EXCLUDED:
            continue
        conn.execute(
            sa.text(
                f"UPDATE {table} SET {name_col} = "
                f"(SELECT {_NAME_EXPR} FROM users u WHERE u.id = {table}.{id_col}) "
                f"WHERE {id_col} IS NOT NULL"
            )
        )


def downgrade() -> None:
    """Drop the snapshots and put the foreign keys back.

    Restoring the constraints fails on a database where a user has since been
    deleted -- which is exactly what the upgrade made possible, and the honest
    failure mode for undoing it.
    """
    conn = op.get_bind()
    sqlite = conn.dialect.name == "sqlite"

    for table, columns in _by_table().items():
        if sqlite:
            with op.batch_alter_table(table, naming_convention=_NAMING) as batch:
                for id_col, name_col, had_fk in columns:
                    if had_fk:
                        batch.create_foreign_key(
                            f"fk_{table}_{id_col}_users", "users", [id_col], ["id"]
                        )
                    batch.drop_column(name_col)
        else:
            for id_col, name_col, had_fk in columns:
                if had_fk:
                    op.create_foreign_key(
                        f"fk_{table}_{id_col}_users", table, "users", [id_col], ["id"]
                    )
                op.drop_column(table, name_col)
