"""Migration 0039 retires Stage 6 without deleting its history.

Decision D2 (SME round two, 2026-09-14): five stages, not six. Every
`submission_stages` row that names `post_approval` is a fact about a
submission that existed when the product had six stages — it becomes
`not_applicable` and stays. A stage row is history.
"""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

_ALEMBIC_BIN = str(Path(sys.executable).parent / "alembic")
_REPO = Path(__file__).resolve().parents[2]


def _run_alembic(db_url: str, target: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    subprocess.run(
        [_ALEMBIC_BIN, "upgrade", target], check=True, env=env, cwd=_REPO
    )


def _seed_six_stage_submission(db_url: str) -> tuple[str, str]:
    engine = create_engine(db_url)
    study_id, sub_id = str(uuid.uuid4()), str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO studies (id, title, pi_name, status, created_at, "
                "updated_at) VALUES (:id, 't', 'pi', 'active', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": study_id},
        )
        conn.execute(
            text(
                "INSERT INTO submissions (id, study_id, kind, created_at, status) "
                "VALUES (:id, :study, 'initial', CURRENT_TIMESTAMP, 'uploaded')"
            ),
            {"id": sub_id, "study": study_id},
        )
        for name, applicability in (
            ("intake", "applicable"),
            ("determination", "applicable"),
            ("post_approval", "applicable"),
        ):
            conn.execute(
                text(
                    "INSERT INTO submission_stages (id, submission_id, "
                    "stage_name, applicability) VALUES (:id, :sub, :name, :app)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "sub": sub_id,
                    "name": name,
                    "app": applicability,
                },
            )
    return study_id, sub_id


def test_post_approval_rows_become_not_applicable_and_are_not_deleted(
    tmp_path: Path,
) -> None:
    db_url = f"sqlite:///{tmp_path / 'migrate.db'}"
    _run_alembic(db_url, "0038_kb_policy_conflicts")
    _, sub_id = _seed_six_stage_submission(db_url)

    _run_alembic(db_url, "0039_five_stages")

    engine = create_engine(db_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT stage_name, applicability FROM submission_stages "
                "WHERE submission_id = :sub ORDER BY stage_name"
            ),
            {"sub": sub_id},
        ).fetchall()
    by_name = {r.stage_name: r.applicability for r in rows}
    assert len(rows) == 3, "a stage row is history; the migration deletes nothing"
    assert by_name["post_approval"] == "not_applicable"
    # Nothing else moved.
    assert by_name["intake"] == "applicable"
    assert by_name["determination"] == "applicable"


def test_0039_adds_the_revision_linkage_columns(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'migrate.db'}"
    _run_alembic(db_url, "0039_five_stages")
    insp = inspect(create_engine(db_url))
    cols = lambda table: {c["name"] for c in insp.get_columns(table)}  # noqa: E731
    assert "kind" in cols("revisions")
    assert "revision_id" in cols("documents")
    assert "revision_id" in cols("findings")
    assert "revision_id" in cols("review_checks")
    assert {
        "source_check_id",
        "source_finding_id",
        "proposed_adequacy",
        "proposed_from_check_id",
        "proposed_check_outcome",
        "proposed_at",
    } <= cols("stipulations")


def test_0039_review_checks_still_unique_per_original_check(tmp_path: Path) -> None:
    """One row per (submission, check) for Stage 4 — and one per (revision,
    check) for a re-review — enforced by the database, not by the runner."""
    import sqlite3

    db_file = tmp_path / "migrate.db"
    _run_alembic(f"sqlite:///{db_file}", "0039_five_stages")
    _, sub_id = _seed_six_stage_submission(f"sqlite:///{db_file}")
    conn = sqlite3.connect(db_file)
    ins = (
        "INSERT INTO review_checks (id, submission_id, check_id, outcome, "
        "revision_id) VALUES (?, ?, 'risks_minimized', 'pass', ?)"
    )
    conn.execute(ins, (str(uuid.uuid4()), sub_id, None))
    try:
        conn.execute(ins, (str(uuid.uuid4()), sub_id, None))
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("two Stage 4 rows for one check were accepted")
    conn.execute(ins, (str(uuid.uuid4()), sub_id, "rev-1"))
    try:
        conn.execute(ins, (str(uuid.uuid4()), sub_id, "rev-1"))
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("two re-review rows for one (revision, check) were accepted")
    conn.execute(ins, (str(uuid.uuid4()), sub_id, "rev-2"))  # a later cycle is fine
