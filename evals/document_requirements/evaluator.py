"""Stage-4-shaped evaluator for the document requirements matrix.

Given a review_type and a set of attached document kinds, return:
- missing_required: kinds with matrix value Y not present (severity major)
- missing_conditional: kinds with matrix value M not present (severity minor)
- satisfied: kinds present whose matrix value is Y or M
- not_applicable: kinds with matrix value N (always — informational)

This shape is what the Stage 4 required-documents check (R5) will produce.
"""
from __future__ import annotations

from typing import TypedDict

from triage.document_requirements import (
    DOCUMENT_KINDS,
    REVIEW_TYPES,
    load_requirements,
)


class EvalResult(TypedDict):
    missing_required: list[str]
    missing_conditional: list[str]
    satisfied: list[str]
    not_applicable: list[str]


def evaluate(review_type: str, attached_kinds: list[str]) -> EvalResult:
    if review_type not in REVIEW_TYPES:
        raise ValueError(
            f"unknown review_type {review_type!r}; "
            f"expected one of {REVIEW_TYPES}"
        )
    unknown_kinds = set(attached_kinds) - set(DOCUMENT_KINDS) - {"other"}
    if unknown_kinds:
        raise ValueError(f"unknown document kinds: {sorted(unknown_kinds)}")

    matrix = load_requirements()[review_type]
    attached_set = set(attached_kinds)

    missing_required: list[str] = []
    missing_conditional: list[str] = []
    satisfied: list[str] = []
    not_applicable: list[str] = []

    for kind in DOCUMENT_KINDS:
        requirement = matrix[kind]
        present = kind in attached_set
        if requirement == "Y":
            (satisfied if present else missing_required).append(kind)
        elif requirement == "M":
            (satisfied if present else missing_conditional).append(kind)
        else:  # N
            not_applicable.append(kind)

    return {
        "missing_required": missing_required,
        "missing_conditional": missing_conditional,
        "satisfied": satisfied,
        "not_applicable": not_applicable,
    }
