"""Pytest wrapper that runs the SME-reviewable eval cases."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from evals.document_requirements.evaluator import evaluate


CASES_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "evals"
    / "document_requirements"
    / "cases.yaml"
)


def _load_cases() -> list[dict]:
    with CASES_PATH.open() as f:
        return yaml.safe_load(f)


@pytest.mark.parametrize("case", _load_cases(), ids=lambda c: c["id"])
def test_case_matches_expected(case: dict) -> None:
    result = evaluate(case["review_type"], case["attached_kinds"])
    assert sorted(result["missing_required"]) == sorted(
        case["expected_missing_required"]
    ), (
        f"[{case['id']}] missing_required mismatch:\n"
        f"  got: {sorted(result['missing_required'])}\n"
        f"  expected: {sorted(case['expected_missing_required'])}"
    )
    assert sorted(result["missing_conditional"]) == sorted(
        case["expected_missing_conditional"]
    ), (
        f"[{case['id']}] missing_conditional mismatch:\n"
        f"  got: {sorted(result['missing_conditional'])}\n"
        f"  expected: {sorted(case['expected_missing_conditional'])}"
    )
    assert sorted(result["satisfied"]) == sorted(case["expected_satisfied"]), (
        f"[{case['id']}] satisfied mismatch:\n"
        f"  got: {sorted(result['satisfied'])}\n"
        f"  expected: {sorted(case['expected_satisfied'])}"
    )
