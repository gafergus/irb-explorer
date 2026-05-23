"""Smoke test for the 0006 backfill migration."""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

# Use the alembic from the same venv as the running Python to avoid picking up
# a system-level alembic that may run under a different Python version.
_ALEMBIC_BIN = str(Path(sys.executable).parent / "alembic")


def _run_alembic(db_url: str, target: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    subprocess.run(
        [_ALEMBIC_BIN, "upgrade", target],
        check=True,
        env=env,
        cwd=Path(__file__).resolve().parent.parent.parent,
    )


def test_backfill_upgrades_existing_submission_to_a_study(tmp_path: Path) -> None:
    db_file = tmp_path / "migrate.db"
    db_url = f"sqlite:///{db_file}"

    # Step the schema to revision 0005 (pre-Study)
    _run_alembic(db_url, "0005_submission_stages")

    # Insert a legacy submission + document so the backfill has something to upgrade
    engine = create_engine(db_url)
    sub_id = str(uuid.uuid4())
    doc_id = str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO submissions (id, created_at, status) "
                "VALUES (:id, '2024-01-01T00:00:00', 'uploaded')"
            ),
            {"id": sub_id},
        )
        conn.execute(
            text(
                "INSERT INTO documents (id, submission_id, kind, filename, "
                "original_path, parse_status, deid_status, created_at) "
                "VALUES (:id, :sid, 'application', 'app.pdf', '/tmp/app.pdf', "
                "'pending', 'pending', '2024-01-01T00:00:00')"
            ),
            {"id": doc_id, "sid": sub_id},
        )

    # Upgrade to head (0006)
    _run_alembic(db_url, "head")

    # Verify a Study row was created and linked
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT s.id, s.title, s.pi_name, s.status, sub.study_id, sub.kind, "
            "sub.submitted_at FROM submissions sub "
            "JOIN studies s ON s.id = sub.study_id WHERE sub.id = :sid"
        ), {"sid": sub_id}).fetchall()

    assert len(rows) == 1
    row = rows[0]
    assert row.title == "(untitled)"
    assert row.pi_name == "(unknown)"
    assert row.status == "active"
    assert row.kind == "initial"
    assert row.submitted_at is not None  # backfilled from created_at

    # And the document kind was renamed
    with engine.connect() as conn:
        kind = conn.execute(
            text("SELECT kind FROM documents WHERE id = :id"), {"id": doc_id}
        ).scalar()
    assert kind == "complete_application"
