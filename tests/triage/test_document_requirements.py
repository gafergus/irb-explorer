"""Tests for the document requirements matrix loader + gap evaluator."""
from __future__ import annotations

import pytest

from triage.document_requirements import (
    DOCUMENT_KINDS,
    REVIEW_TYPES,
    evaluate_requirements,
    load_requirements,
)


def test_loader_returns_seven_review_types() -> None:
    data = load_requirements()
    assert set(data.keys()) == set(REVIEW_TYPES)


def test_each_review_type_has_all_twelve_document_kinds() -> None:
    data = load_requirements()
    for review_type, row in data.items():
        assert set(row.keys()) == set(DOCUMENT_KINDS), (
            f"{review_type} is missing/has extra kinds: {set(row.keys()) ^ set(DOCUMENT_KINDS)}"
        )


def test_all_values_are_ymn() -> None:
    data = load_requirements()
    for review_type, row in data.items():
        for kind, value in row.items():
            assert value in ("Y", "M", "N"), (
                f"{review_type}.{kind} = {value!r}, expected Y/M/N"
            )


def test_exempt_complete_application_is_required() -> None:
    """Sanity check vs. the xlsx: Complete App is Y for every review type."""
    data = load_requirements()
    for review_type in REVIEW_TYPES:
        assert data[review_type]["complete_application"] == "Y", (
            f"complete_application should be Y for {review_type}"
        )


# ---------------------------------------------------------------------------
# evaluate_requirements — the product gap-computation (R4 Task 4)
# ---------------------------------------------------------------------------


def test_evaluate_requirements_partitions_against_yaml() -> None:
    """expedited_drug with a partial attachment set: the result must be the
    exact Y/M/N partition of DOCUMENT_KINDS per the SME-owned YAML."""
    review_type = "expedited_drug"
    matrix = load_requirements()[review_type]
    attached = ["complete_application", "protocol", "other"]  # "other" ignored

    gaps = evaluate_requirements(review_type, attached)

    assert gaps.review_type == review_type
    expected_satisfied = [
        k for k in DOCUMENT_KINDS if matrix[k] in ("Y", "M") and k in attached
    ]
    expected_missing_required = [
        k for k in DOCUMENT_KINDS if matrix[k] == "Y" and k not in attached
    ]
    expected_missing_conditional = [
        k for k in DOCUMENT_KINDS if matrix[k] == "M" and k not in attached
    ]
    expected_not_applicable = [k for k in DOCUMENT_KINDS if matrix[k] == "N"]
    assert gaps.satisfied == expected_satisfied
    assert gaps.missing_required == expected_missing_required
    assert gaps.missing_conditional == expected_missing_conditional
    assert gaps.not_applicable == expected_not_applicable

    # The four buckets partition DOCUMENT_KINDS exactly (no overlap, no loss).
    everything = (
        gaps.satisfied
        + gaps.missing_required
        + gaps.missing_conditional
        + gaps.not_applicable
    )
    assert sorted(everything) == sorted(DOCUMENT_KINDS)


def test_evaluate_requirements_all_attached_has_no_gaps() -> None:
    gaps = evaluate_requirements("convened_device", list(DOCUMENT_KINDS))
    assert gaps.missing_required == []
    assert gaps.missing_conditional == []


def test_evaluate_requirements_unknown_review_type_raises() -> None:
    with pytest.raises(ValueError, match="unknown review_type"):
        evaluate_requirements("full_board", [])


def test_evaluate_requirements_unknown_kind_raises() -> None:
    with pytest.raises(ValueError, match="unknown document kinds"):
        evaluate_requirements("exempt", ["napkin_sketch"])


def test_eval_harness_delegates_to_product_function() -> None:
    """The evals evaluator must return the same partition as the product
    function — they share one implementation (R4 Task 4)."""
    from evals.document_requirements.evaluator import evaluate

    attached = ["complete_application"]
    gaps = evaluate_requirements("exempt", attached)
    result = evaluate("exempt", attached)
    assert result == {
        "missing_required": gaps.missing_required,
        "missing_conditional": gaps.missing_conditional,
        "satisfied": gaps.satisfied,
        "not_applicable": gaps.not_applicable,
    }


def test_document_kind_enum_matches_matrix_kinds() -> None:
    """Every DocumentKind value must be either a matrix kind or "other".

    evaluate_requirements raises ValueError on kinds outside the matrix
    plus "other"; a DocumentKind member added without a matrix row would
    500 the polled triage/submission GETs once a classification exists.
    """
    from db.models import DocumentKind
    from triage.document_requirements import DOCUMENT_KINDS

    assert {k.value for k in DocumentKind} == set(DOCUMENT_KINDS) | {"other"}
