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

**This migration does not downgrade, and refuses rather than pretending to.**
The ``*_name`` columns are, for any row whose actor has since been deleted,
the only surviving record of who acted -- so ``DROP COLUMN`` on the seventeen
of them destroys evidence, not schema. See :func:`downgrade`.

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


def _pg_fk_name(conn: Connection, table: str, column: str) -> str:
    """The real constraint name Postgres gave this FK. Raises if it cannot say.

    Batch mode does not recreate tables outside SQLite, so on Postgres the
    constraint has to be dropped by its actual name -- which alembic generated
    when the table was created and never wrote down anywhere we can read.

    Three things this query is careful about, each of which was wrong when it
    was first written and none of which SQLite could have surfaced:

    - **Schema-qualified.** `pg_class.relname` is not unique across an
      instance. Without the namespace join, a same-named table in another
      schema on the search path -- a staging copy, a `pg_dump` restored
      beside the live one -- could hand back a constraint on the wrong table,
      and the DROP would land there.
    - **Restricted to FKs that actually reference `users`,** and to
      single-column ones. `att.attnum = ANY(con.conkey)` matches a composite
      FK that merely *includes* this column; dropping that is not the edit
      this migration means to make.
    - **Deterministic and asserted single.** `LIMIT 1` with no ORDER BY takes
      whatever the planner happened to return first. If a table somehow
      carries two qualifying constraints on one column, silently picking one
      is a coin flip performed on a production schema.

    Returning `None` was the fourth defect and is why this now raises. The
    caller skipped the drop on a null and reported success, so a Postgres
    upgrade could leave every attribution FK in place -- and the migration
    exists to remove them. `_reset_admin` would still raise `IntegrityError`,
    a user still could not be deleted, and `alembic current` would say 0031.
    A migration that cannot do what it claims must stop, loudly, inside its
    own transaction.

    UNPROVEN ON A REAL SERVER. Everything above is a static fix to code that
    has never executed: `tests/conftest.py` stands up SQLite unless
    `TEST_DATABASE_URL` is set, and this branch is unreachable there. What
    still needs a real Postgres run is the whole `else` arm of `upgrade()` --
    that the names come back at all, that `op.drop_column`/`op.add_column`
    outside batch mode do what is expected on these seventeen columns, and
    that the assertion below never fires on a schema alembic actually built.
    Minimum credible coverage: the Postgres service job running
    `tests/attribution/` and `tests/audit/` against a database migrated from
    0027, not from `head`.
    """
    names = conn.execute(
        sa.text(
            "SELECT con.conname FROM pg_constraint con "
            "JOIN pg_class rel ON rel.oid = con.conrelid "
            "JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace "
            "JOIN pg_class ref ON ref.oid = con.confrelid "
            "JOIN pg_attribute att ON att.attrelid = rel.oid "
            "AND att.attnum = con.conkey[1] "
            "WHERE con.contype = 'f' "
            "AND nsp.nspname = current_schema() "
            "AND rel.relname = :t AND ref.relname = 'users' "
            "AND att.attname = :c AND array_length(con.conkey, 1) = 1 "
            "ORDER BY con.conname"
        ),
        {"t": table, "c": column},
    ).scalars().all()
    if len(names) != 1:
        raise RuntimeError(
            f"0031: expected exactly one foreign key from {table}.{column} to "
            f"users.id in the current schema, found {len(names)}: {names}. "
            "Refusing to guess -- this migration's whole purpose is to remove "
            "that constraint, and completing without doing so would leave the "
            "schema claiming 0031 while a user still cannot be deleted."
        )
    return names[0]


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
                # No `if name:` guard: `_pg_fk_name` raises rather than
                # returning None, because a skipped drop reported as a
                # success is the failure mode this arm is most likely to
                # have.
                op.drop_constraint(
                    _pg_fk_name(conn, table, id_col), table, type_="foreignkey"
                )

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
    """Refuses. This migration is not reversible without destroying evidence.

    The columns it created are, for some rows, the ONLY surviving record of
    who acted. That is not a side effect — it is the migration's entire
    purpose. Dropping the foreign keys is what made a user deletable at all
    (`desktop/main.py::_reset_admin`), and the moment one is deleted the
    `*_name` snapshot is all that is left of their name on every finding,
    determination, letter and KB document they touched. `DROP COLUMN` on all
    seventeen would erase exactly that, silently, in a command whose name
    promises to undo something.

    The alternative shape — drop the columns and recreate the FKs — cannot
    even reach that point on a database where a deletion has happened: the
    constraint fails on the first orphaned id. So the honest downgrade
    already only "worked" on the installs that had nothing to lose, and on
    those it still destroyed the historical names.

    **The deliberate path, if a rollback is genuinely wanted:** restore the
    database from a backup taken before 0031 ran. That is the operation this
    would be pretending to be, and doing it explicitly makes the loss a
    decision somebody made rather than a side effect of a command.

    A refusal rather than an empty body: `alembic downgrade` reporting
    success while leaving the schema at 0031 would be its own lie, and a
    quieter one.
    """
    raise NotImplementedError(
        "0031_attribution_snapshots cannot be downgraded: the *_name columns "
        "it created are, for any row whose actor has since been deleted, the "
        "only surviving record of who acted, and dropping them destroys "
        "evidence rather than schema. Restore from a backup taken before "
        "this migration ran."
    )
