"""Migration 0031 against a POPULATED database.

The autouse fixture migrates an empty file, so the backfill never runs in the
rest of the suite — and the backfill is the only thing that gives an existing
install any attribution at all for work done before today. A silent
regression there would leave every historical finding, determination and
audit row with a null name and nobody the wiser until someone was deleted.

This stops at 0029, seeds rows the way a live install has them, then migrates
to head and reads the names back.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _alembic(db: Path, target: str) -> None:
    """Run alembic through the interpreter running the suite (CI installs into
    the system environment; a hardcoded .venv/bin/alembic assumes a checkout)."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", target],
        cwd=REPO_ROOT,
        env={**os.environ, "DATABASE_URL": f"sqlite:///{db}", "PYTHONPATH": "src"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_backfill_names_every_actor_column_from_the_users_table(tmp_path):
    """Mutation: delete the backfill UPDATE loop at the end of `upgrade()` —
    the columns exist and every historical row's name is null, so the trail
    silently loses everyone who acted before the migration ran.

    Second mutation: change `_NAME_EXPR`'s precedence so it disagrees with
    `attribution.display_name_of` — a backfilled row and a row written a
    minute later would then name the same person differently.
    """
    db = tmp_path / "backfill.db"
    _alembic(db, "0029_system_admin")

    con = sqlite3.connect(db)
    con.executescript(
        """
        INSERT INTO users (id, subject_id, email, display_name, institution,
                           role, created_at)
        VALUES ('u-1', 'idp:dana', 'dana@example.edu', 'Dana Reyes', 'TU',
                'admin', '2026-01-01 09:00:00'),
               ('u-2', 'idp:sam', 'sam@example.edu', NULL, 'TU',
                'user', '2026-01-01 09:00:00');

        INSERT INTO studies (id, title, pi_name, status, created_at, updated_at)
        VALUES ('st-1', 't', 'pi', 'active', '2026-01-01 09:00:00',
                '2026-01-01 09:00:00');
        INSERT INTO submissions (id, study_id, kind, status, created_at,
                                 analyst_user_id_fk)
        VALUES ('sub-1', 'st-1', 'initial', 'deidentified',
                '2026-01-01 09:00:00', 'u-1');

        INSERT INTO review_checks (id, submission_id, check_id, outcome,
                                   created_at)
        VALUES ('rc-1', 'sub-1', 'risks_minimized', 'fail_major',
                '2026-01-01 09:05:00');
        INSERT INTO findings (id, submission_id, check_id, review_check_id,
                              severity, status, finding_text, created_at,
                              analyst_user_id)
        VALUES ('f-1', 'sub-1', 'risks_minimized', 'rc-1', 'major',
                'accepted', 'text', '2026-01-01 09:06:00', 'u-1'),
               ('f-2', 'sub-1', 'risks_minimized', 'rc-1', 'minor',
                'accepted', 'text', '2026-01-01 09:07:00', 'u-2'),
               ('f-3', 'sub-1', 'risks_minimized', 'rc-1', 'minor',
                'pending', 'text', '2026-01-01 09:08:00', NULL);

        INSERT INTO determinations (id, submission_id, outcome, decided_by,
                                    created_at)
        VALUES ('d-1', 'sub-1', 'approved', 'u-1', '2026-01-01 09:10:00');

        INSERT INTO audit_events (id, timestamp, user_id, user_id_fk,
                                  event_type, payload, seq, prev_hash,
                                  row_hash)
        VALUES ('e-1', '2026-01-01 09:11:00', 'dana@example.edu', 'u-1',
                'determination.outcome_chosen', '{}', 1, 'x', 'y');
        """
    )
    con.commit()
    con.close()

    _alembic(db, "head")

    con = sqlite3.connect(db)
    names = dict(
        con.execute("SELECT id, analyst_user_name FROM findings").fetchall()
    )
    submission_name = con.execute(
        "SELECT analyst_user_name FROM submissions WHERE id = 'sub-1'"
    ).fetchone()[0]
    determination_name = con.execute(
        "SELECT decided_by_name FROM determinations WHERE id = 'd-1'"
    ).fetchone()[0]
    event_name = con.execute(
        "SELECT user_name FROM audit_events WHERE id = 'e-1'"
    ).fetchone()[0]
    con.close()

    assert names["f-1"] == "Dana Reyes"
    # No display name: the migration falls back the same way the product does
    # (display_name -> username -> email -> id), so the two never disagree.
    assert names["f-2"] == "sam@example.edu"
    # Nobody acted, so nobody is named. Backfilling a name here would invent
    # an actor for a finding that has none.
    assert names["f-3"] is None
    assert submission_name == "Dana Reyes"
    assert determination_name == "Dana Reyes"
    # `audit_events` is the ONE table excluded from the backfill, and this is
    # the assertion that used to say the opposite. Those rows are hash-chained
    # and `compute_row_hash` folds `user_name` into the material whenever it
    # is truthy, so naming a pre-0031 row after the fact changes what its
    # stored `row_hash` covers and the whole trail stops verifying — see
    # `_BACKFILL_EXCLUDED` in the migration and
    # `tests/audit/test_chain_migration.py::
    # test_0031_does_not_break_the_chain_on_a_populated_table`, which is where
    # the consequence is asserted. Nothing is lost that cannot be recovered:
    # `attribution.attributed_name` falls back to the live `users` row.
    #
    # Mutation: remove the exclusion. This flips to "Dana Reyes" and the
    # chain test fails.
    assert event_name is None


def test_the_upgrade_leaves_no_foreign_key_on_an_actor_column(tmp_path):
    """Read the migrated schema itself: the constraints are gone from the
    tables that were rebuilt, and the four access FKs are not.

    Mutation: drop the `batch_alter_table` naming_convention (or the
    `drop_constraint` calls) — the columns get their names, the FKs stay, and
    deleting a user still raises. The migration would look like it worked.
    """
    db = tmp_path / "shape.db"
    _alembic(db, "head")

    con = sqlite3.connect(db)

    def fks_to_users(table: str) -> set[str]:
        rows = con.execute(f"PRAGMA foreign_key_list('{table}')").fetchall()
        # (id, seq, table, from, to, on_update, on_delete, match)
        return {r[3] for r in rows if r[2] == "users"}

    actor = {
        "findings": "analyst_user_id",
        "determinations": "decided_by",
        "audit_events": "user_id_fk",
        "kb_documents": "uploaded_by",
        "submissions": "analyst_user_id_fk",
        "system_admins": "granted_by",
    }
    for table, column in actor.items():
        assert column not in fks_to_users(table), (
            f"{table}.{column} still has a foreign key to users.id"
        )

    for table in ("user_module_roles", "system_admins", "super_admin_grants",
                  "user_sessions"):
        assert "user_id" in fks_to_users(table), (
            f"{table}.user_id lost its FK — access must not outlive the account"
        )
    con.close()


def _migration_0031():
    """The migration module, loaded by path — `alembic/versions/` is not a
    package on `sys.path`."""
    import importlib.util

    path = REPO_ROOT / "alembic" / "versions" / "0031_attribution_snapshots.py"
    spec = importlib.util.spec_from_file_location("_m0031", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_downgrade_refuses_rather_than_dropping_the_snapshots():
    """`alembic downgrade` on 0031 would drop all seventeen `*_name` columns.

    For any row whose actor has since been deleted — which this migration is
    what made possible — that column is the ONLY surviving record of who
    acted. Dropping it destroys evidence, not schema, and it does so under a
    command whose name promises to undo something.

    Mutation: restore the old body (recreate the FKs, `op.drop_column` each
    name). It runs green on a database where nobody has been deleted, having
    silently erased every historical actor's name; on one where somebody has,
    it fails halfway with the constraint, after the drops.

    Second mutation: make the body `pass`. Alembic reports success and stamps
    0030 while the schema is still at 0031 — a quieter lie than the first.
    """
    import pytest

    with pytest.raises(NotImplementedError, match="cannot be downgraded"):
        _migration_0031().downgrade()


def test_the_postgres_fk_lookup_refuses_to_report_success_on_nothing():
    """The Postgres arm's silent-skip defect, pinned without a Postgres.

    `_pg_fk_name` returned `None` when it found no constraint, and the caller
    skipped the drop and carried on. A Postgres upgrade could therefore finish
    with every attribution FK still in place: `alembic current` says 0031, and
    a user still cannot be deleted, which is the entire thing 0031 exists to
    change.

    Driven with a stub connection because `pg_constraint` does not exist on
    SQLite and this branch has never executed anywhere. It pins the contract —
    no name, no success — not the SQL, which still needs a real Postgres run.

    Mutation: return `names[0] if names else None`. This stops raising, and
    the migration goes back to being able to no-op its way to green.
    """
    import pytest

    class _Empty:
        def execute(self, *_args, **_kwargs):
            return self

        def scalars(self):
            return self

        def all(self):
            return []

    with pytest.raises(RuntimeError, match="expected exactly one foreign key"):
        _migration_0031()._pg_fk_name(_Empty(), "findings", "analyst_user_id")
