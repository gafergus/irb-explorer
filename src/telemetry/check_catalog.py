"""Suggestion catalog validator CLI.

Run as::

    PYTHONPATH=src .venv/bin/python -m telemetry.check_catalog validate

Exits 0 when the catalog is valid; exits non-zero with problems printed to
stderr when not.

Mirrors the structure of ``src/corpus/check_mapping.py``'s CLI exactly.
"""

from __future__ import annotations

import sys

from telemetry.catalog import load_catalog, validate_catalog


def _cli_validate() -> int:
    problems = validate_catalog()
    if problems:
        # Report problems immediately — load_catalog() would raise if the file
        # is missing, so we must not call it when validate_catalog already
        # flagged a missing-file problem.
        print(
            f"FAILED — {len(problems)} problem(s) found:",
            file=sys.stderr,
        )
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    catalog = load_catalog()
    total = len(catalog.suggestions)
    print(
        f"OK — {total} suggestion IDs validated against check_to_section.yaml."
    )
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 1 or argv[0] != "validate":
        print("usage: python -m telemetry.check_catalog validate", file=sys.stderr)
        return 2
    return _cli_validate()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
