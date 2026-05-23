"""Tests for the document requirements matrix loader."""
from __future__ import annotations

from triage.document_requirements import REVIEW_TYPES, DOCUMENT_KINDS, load_requirements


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
