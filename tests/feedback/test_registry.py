"""Registry coverage — the mitigation for having no DB-level FK.

``element_feedback`` is polymorphic, so the database cannot check that a target
exists. These tests are what stands in for that constraint.
"""

from __future__ import annotations

import pytest

from db.models import RERUNNABLE_ELEMENT_TYPES, ElementType
from db.session import SessionLocal
from feedback.registry import (
    REGISTRY,
    ElementNotFound,
    ElementTypeUnsupported,
    is_rerunnable,
    resolve,
    spec_for,
    suggestion_id_for,
)


def test_every_element_type_has_a_registry_entry() -> None:
    """A new ElementType without an entry must fail here, not at runtime."""
    assert set(REGISTRY) == set(ElementType)


def test_registry_rerunnable_matches_the_model_constant() -> None:
    """Two declarations of the same fact must not drift."""
    from_registry = {et for et in ElementType if REGISTRY[et].rerunnable}
    assert from_registry == set(RERUNNABLE_ELEMENT_TYPES)


@pytest.mark.parametrize("element_type", sorted(RERUNNABLE_ELEMENT_TYPES))
def test_rerunnable_types_have_a_backing_model(element_type: ElementType) -> None:
    """You cannot re-run something with no row to re-run against."""
    assert spec_for(element_type).model is not None
    assert is_rerunnable(element_type)


@pytest.mark.parametrize(
    "element_type",
    [ElementType.DETERMINATION, ElementType.STIPULATION, ElementType.LETTER_SECTION],
)
def test_capture_only_types_are_not_rerunnable(element_type: ElementType) -> None:
    """A steer button on a Jinja render or a pure function would be a lie."""
    assert not is_rerunnable(element_type)


def test_letter_section_has_no_backing_row() -> None:
    """Letter sections are addressed by heading locator, not by id."""
    assert spec_for(ElementType.LETTER_SECTION).model is None


def test_resolve_raises_for_a_missing_row() -> None:
    with SessionLocal() as session:
        with pytest.raises(ElementNotFound):
            resolve(session, ElementType.REVIEW_CHECK, "does-not-exist")


def test_resolve_raises_for_a_type_with_no_row() -> None:
    with SessionLocal() as session:
        with pytest.raises(ElementTypeUnsupported):
            resolve(session, ElementType.LETTER_SECTION, "anything")


# --- catalog wiring ---------------------------------------------------------


class _FakeCheck:
    check_id = "data_monitoring"
    gate = "is_research"


def test_review_check_suggestion_id_is_catalog_shaped() -> None:
    got = suggestion_id_for(ElementType.REVIEW_CHECK, _FakeCheck())
    assert got == "review.check.data_monitoring"


def test_finding_shares_the_review_check_suggestion_namespace() -> None:
    """A finding is the deficiency form of its check; same catalog entry."""
    assert suggestion_id_for(ElementType.FINDING, _FakeCheck()) == (
        "review.check.data_monitoring"
    )


def test_gate_suggestion_id_is_catalog_shaped() -> None:
    got = suggestion_id_for(ElementType.JURISDICTIONAL_CHECK, _FakeCheck())
    assert got == "juris.gate.is_research"


def test_triage_has_a_fixed_suggestion_id() -> None:
    assert suggestion_id_for(ElementType.TRIAGE_CLASSIFICATION, object()) == (
        "triage.classification"
    )


@pytest.mark.parametrize(
    "element_type",
    [ElementType.DETERMINATION, ElementType.STIPULATION, ElementType.LETTER_SECTION],
)
def test_types_without_a_catalog_entry_return_none(element_type: ElementType) -> None:
    """None means 'capture only' — the caller must skip emission, not invent an id.

    corpus/suggestion_catalog.yaml is SME-owned; adding determination /
    letters IDs is a catalog version bump and an SME action.
    """
    assert suggestion_id_for(element_type, object()) is None


def test_every_produced_suggestion_id_exists_in_the_catalog() -> None:
    """Guard against a prefix typo silently producing an unratified id."""
    from telemetry.catalog import load_catalog

    known = set(load_catalog().suggestions)
    for element_type in (
        ElementType.REVIEW_CHECK,
        ElementType.FINDING,
        ElementType.JURISDICTIONAL_CHECK,
        ElementType.TRIAGE_CLASSIFICATION,
    ):
        sid = suggestion_id_for(element_type, _FakeCheck())
        assert sid in known, f"{element_type}: {sid!r} is not in the catalog"
