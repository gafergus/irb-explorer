"""Walk every case in cases.yaml and print a human-readable report.

Usage:
    .venv/bin/python -m evals.document_requirements.run

SMEs can run this directly to see per-case pass/fail with diff details.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

from evals.document_requirements.evaluator import evaluate

CASES_PATH = Path(__file__).resolve().parent / "cases.yaml"


def main() -> int:
    with CASES_PATH.open() as f:
        cases = yaml.safe_load(f)

    passed = 0
    failed = 0
    for case in cases:
        result = evaluate(case["review_type"], case["attached_kinds"])
        issues = []
        for field in ("missing_required", "missing_conditional", "satisfied"):
            got = sorted(result[field])
            expected = sorted(case[f"expected_{field}"])
            if got != expected:
                issues.append(f"  {field}: got={got} expected={expected}")
        if issues:
            failed += 1
            print(f"[FAIL] {case['id']}: {case['description'].strip()}")
            for line in issues:
                print(line)
        else:
            passed += 1
            print(f"[PASS] {case['id']}")
    print()
    print(f"Summary: {passed} passed, {failed} failed, {len(cases)} total")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
