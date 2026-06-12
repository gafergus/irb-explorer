"""Stage-4-shaped evaluator for the document requirements matrix.

Thin wrapper over the product gap-computation in
`triage.document_requirements.evaluate_requirements` (R4 Task 4 lifted the
logic into product code; the eval harness delegates so the two can never
drift). The `EvalResult` shape is preserved for the SME-reviewable cases
in cases.yaml and the pytest CI gate.

Given a review_type and a set of attached document kinds, return:
- missing_required: kinds with matrix value Y not present (severity major)
- missing_conditional: kinds with matrix value M not present (severity minor)
- satisfied: kinds present whose matrix value is Y or M
- not_applicable: kinds with matrix value N (always — informational)
"""
from __future__ import annotations

from typing import TypedDict

from triage.document_requirements import evaluate_requirements


class EvalResult(TypedDict):
    missing_required: list[str]
    missing_conditional: list[str]
    satisfied: list[str]
    not_applicable: list[str]


def evaluate(review_type: str, attached_kinds: list[str]) -> EvalResult:
    gaps = evaluate_requirements(review_type, attached_kinds)
    return {
        "missing_required": gaps.missing_required,
        "missing_conditional": gaps.missing_conditional,
        "satisfied": gaps.satisfied,
        "not_applicable": gaps.not_applicable,
    }
