"""Human-readable runner for the letter golden-file eval.

    PYTHONPATH=src .venv/bin/python -m evals.letters.run
    PYTHONPATH=src .venv/bin/python -m evals.letters.run --update-golden
    PYTHONPATH=src .venv/bin/python -m evals.letters.run --show approved_expedited

Runs against a throwaway SQLite database in a temp directory, so it never
touches the dev DB. The pytest gate (``tests/evals/test_letters_eval.py``)
covers the same cases using the suite's isolated-database fixture.
"""

from __future__ import annotations

import argparse
import difflib
import os
import sys
import tempfile
from pathlib import Path


def _bootstrap_temp_db(tmp: Path) -> None:
    """Point config + storage at a temp dir, then migrate a fresh DB."""
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp / 'eval.db'}"
    os.environ["STORAGE_DIR"] = str(tmp / "storage")

    from alembic import command
    from alembic.config import Config

    from db.session import reset_engine

    reset_engine()

    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(cfg, "head")


def _diff(golden: str, rendered: str, case_id: str) -> str:
    return "".join(
        difflib.unified_diff(
            golden.splitlines(keepends=True),
            rendered.splitlines(keepends=True),
            fromfile=f"golden/{case_id}.md",
            tofile=f"rendered/{case_id}.md",
        )
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="evals.letters.run")
    parser.add_argument(
        "--update-golden",
        action="store_true",
        help="rewrite golden files from the current templates (read the diff!)",
    )
    parser.add_argument("--show", metavar="CASE_ID", help="print one rendered letter")
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory() as tmpdir:
        _bootstrap_temp_db(Path(tmpdir))

        from db.session import SessionLocal
        from evals.letters.evaluator import load_cases, run_case, write_golden

        as_of, cases = load_cases()
        failures = 0
        lint_failures = 0

        print(f"Letter rendering eval — {len(cases)} cases, as of {as_of:%Y-%m-%d}\n")

        for case in cases:
            with SessionLocal() as session:
                result = run_case(session, case, as_of)
                session.rollback()

            if args.show == case.id:
                print(result.rendered)
                return 0

            if args.update_golden:
                path = write_golden(result)
                print(f"  wrote {path.relative_to(Path.cwd()) if path.is_absolute() and str(path).startswith(str(Path.cwd())) else path}")
                continue

            if result.unexpected_lint_errors:
                lint_failures += 1
                codes = ", ".join(sorted(result.unexpected_lint_errors))
                print(f"  LINT   {case.id}: unexpected banned vocabulary — {codes}")
            if result.stale_lint_expectations:
                lint_failures += 1
                codes = ", ".join(sorted(result.stale_lint_expectations))
                print(
                    f"  LINT   {case.id}: expected_lint_errors lists {codes}, "
                    "which no longer occurs — remove it from cases.yaml"
                )

            if not result.golden_exists:
                failures += 1
                print(f"  NEW    {case.id} — no golden file. Run --update-golden.")
            elif not result.matches:
                failures += 1
                print(f"  DIFF   {case.id}")
                print(_diff(result.golden or "", result.rendered, case.id))
            else:
                print(f"  ok     {case.id}  ({case.outcome})")

        if args.update_golden:
            print("\nGolden files rewritten. Review the git diff before committing.")
            return 0

        print()
        if failures or lint_failures:
            print(f"FAILED — {failures} golden mismatch(es), {lint_failures} lint failure(s).")
            return 1
        print(f"OK — {len(cases)} letters render exactly as recorded.")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
