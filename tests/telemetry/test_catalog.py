"""Tests for the suggestion catalog loader and validator.

Guards the same contract as tests/corpus/test_mapping_validates.py:
every review.check.* and juris.gate.* ID in the catalog must resolve to a
real key in corpus/check_to_section.yaml. A rename there will fail CI visibly.

The juris.gate.* keys (is_research, human_subjects, institution_engaged)
entered check_to_section.yaml with the R3 gate citations (SME answer packet
A1; OHRP guidance ingestion approved in A2, 2026-06-10), so they are
cross-referenced exactly like review.check.* IDs.
"""

from __future__ import annotations

import pytest

from corpus.check_mapping import load_check_mapping
from telemetry.catalog import (
    SuggestionNotFound,
    get_suggestion,
    load_catalog,
    validate_catalog,
)


# ---------------------------------------------------------------------------
# Catalog loads cleanly
# ---------------------------------------------------------------------------


def test_catalog_loads() -> None:
    catalog = load_catalog()
    assert catalog.version == "0.1.0"
    assert len(catalog.suggestions) > 0


def test_catalog_is_frozen() -> None:
    catalog = load_catalog()
    with pytest.raises(Exception):
        catalog.version = "mutated"  # type: ignore[misc]


def test_catalog_validates_clean() -> None:
    """The shipped catalog must have no validation problems."""
    problems = validate_catalog()
    assert problems == [], f"catalog validation failed: {problems}"


# ---------------------------------------------------------------------------
# review.check.* and juris.gate.* IDs resolve to real check_to_section.yaml keys
# ---------------------------------------------------------------------------


def test_every_review_check_id_resolves_to_real_check() -> None:
    """Hard guard: any review.check.* suggestion ID must correspond to a
    real key in corpus/check_to_section.yaml. Renames in check_to_section.yaml
    cascade visibly here."""
    catalog = load_catalog()
    check_mapping = load_check_mapping()
    bad: list[str] = []
    for sid in catalog.suggestions:
        if sid.startswith("review.check."):
            check_id = sid[len("review.check."):]
            if check_id not in check_mapping:
                bad.append(sid)
    assert not bad, f"review.check.* IDs not in check_to_section.yaml: {bad}"


def test_juris_gate_ids_resolve_to_check_to_section_keys() -> None:
    """The R3 gate citations put the three gate keys into
    check_to_section.yaml (SME answer packets A1/A2), so juris.gate.* IDs are
    cross-referenced there exactly like review.check.* IDs."""
    check_mapping = load_check_mapping()
    catalog = load_catalog()
    bad: list[str] = []
    for sid in catalog.suggestions:
        if sid.startswith("juris.gate."):
            gate_key = sid[len("juris.gate."):]
            if gate_key not in check_mapping:
                bad.append(sid)
    assert not bad, f"juris.gate.* IDs not in check_to_section.yaml: {bad}"


def test_gate_keys_cite_signed_off_sections() -> None:
    """A1-signed gate citation list — exact contents."""
    check_mapping = load_check_mapping()
    assert check_mapping["is_research"].citations == ["45_CFR_46.102(l)"]
    assert check_mapping["human_subjects"].citations == ["45_CFR_46.102(e)"]
    assert check_mapping["institution_engaged"].citations == ["OHRP_GUIDANCE_engagement"]


# ---------------------------------------------------------------------------
# Expected IDs are present
# ---------------------------------------------------------------------------


def test_required_juris_gate_ids_present() -> None:
    catalog = load_catalog()
    required = {
        "juris.gate.is_research",
        "juris.gate.human_subjects",
        "juris.gate.institution_engaged",
    }
    missing = required - set(catalog.suggestions.keys())
    assert not missing, f"missing juris.gate IDs: {missing}"


def test_required_triage_id_present() -> None:
    catalog = load_catalog()
    assert "triage.classification" in catalog.suggestions


def test_required_determination_id_present() -> None:
    catalog = load_catalog()
    assert "determination.outcome" in catalog.suggestions


def test_required_docs_id_present() -> None:
    catalog = load_catalog()
    assert "review.required_docs" in catalog.suggestions


def test_catalog_ids_cover_all_check_mapping_keys() -> None:
    """Every key in check_to_section.yaml must have a corresponding
    review.check.* (Stage 4) or juris.gate.* (Stage 2) entry in the catalog."""
    catalog = load_catalog()
    check_mapping = load_check_mapping()
    catalog_check_ids = {
        sid[len("review.check."):]
        for sid in catalog.suggestions
        if sid.startswith("review.check.")
    } | {
        sid[len("juris.gate."):]
        for sid in catalog.suggestions
        if sid.startswith("juris.gate.")
    }
    missing = set(check_mapping.keys()) - catalog_check_ids
    assert not missing, f"check_to_section.yaml keys missing from catalog: {missing}"


# ---------------------------------------------------------------------------
# Outcome codes
# ---------------------------------------------------------------------------


def test_juris_gate_outcome_codes() -> None:
    catalog = load_catalog()
    entry = catalog.suggestions["juris.gate.is_research"]
    assert set(entry.outcome_codes) == {"yes", "no", "needs_review"}


def test_triage_classification_outcome_codes() -> None:
    catalog = load_catalog()
    entry = catalog.suggestions["triage.classification"]
    expected = {
        "exempt",
        "expedited_other",
        "expedited_drug",
        "expedited_device",
        "convened_other",
        "convened_drug",
        "convened_device",
    }
    assert set(entry.outcome_codes) == expected


def test_determination_outcome_codes() -> None:
    catalog = load_catalog()
    entry = catalog.suggestions["determination.outcome"]
    expected = {
        "approved",
        "contingent",
        "deferred",
        "disapproved",
        "not_research",
        "nhsr",
        "not_engaged",
    }
    assert set(entry.outcome_codes) == expected


def test_review_check_outcome_codes() -> None:
    catalog = load_catalog()
    entry = catalog.suggestions["review.check.risks_minimized"]
    assert set(entry.outcome_codes) == {"pass", "fail_major", "fail_minor", "not_applicable"}


def test_required_docs_outcome_codes() -> None:
    catalog = load_catalog()
    entry = catalog.suggestions["review.required_docs"]
    assert set(entry.outcome_codes) == {"complete", "missing_required", "missing_conditional"}


# ---------------------------------------------------------------------------
# Reason codes and disposition actions
# ---------------------------------------------------------------------------


def test_reason_codes_present() -> None:
    catalog = load_catalog()
    expected = {
        "false_positive",
        "evidence_insufficient",
        "local_policy",
        "duplicate",
        "analyst_judgment",
    }
    assert set(catalog.reason_codes) == expected


def test_disposition_actions_present() -> None:
    catalog = load_catalog()
    expected = {"accept", "modify", "reject", "override", "needs_clarification"}
    assert set(catalog.disposition_actions) == expected


# ---------------------------------------------------------------------------
# get_suggestion lookup
# ---------------------------------------------------------------------------


def test_get_suggestion_returns_entry() -> None:
    entry = get_suggestion("triage.classification")
    assert entry is not None
    assert "exempt" in entry.outcome_codes


def test_get_suggestion_unknown_id_raises() -> None:
    with pytest.raises(SuggestionNotFound):
        get_suggestion("does.not.exist")


def test_get_suggestion_unknown_id_message() -> None:
    with pytest.raises(SuggestionNotFound, match="does.not.exist"):
        get_suggestion("does.not.exist")


# ---------------------------------------------------------------------------
# No postapproval IDs
# ---------------------------------------------------------------------------


def test_no_postapproval_ids_exist() -> None:
    """Post-approval / RNI entries are explicitly out of scope until SME
    sign-off. Guard against accidental additions."""
    catalog = load_catalog()
    bad = [sid for sid in catalog.suggestions if sid.startswith("postapproval")]
    assert not bad, f"unexpected postapproval IDs in catalog: {bad}"


# ---------------------------------------------------------------------------
# Validation catches bad catalog data
# ---------------------------------------------------------------------------


def test_validation_detects_nonexistent_review_check() -> None:
    """A catalog with a review.check.nonexistent entry must produce problems."""
    from telemetry.catalog import _validate_suggestions

    bad_suggestions = {
        "review.check.nonexistent_key_xyz": {"outcome_codes": ["pass", "fail_major"]},
    }
    problems = _validate_suggestions(bad_suggestions)
    assert len(problems) > 0
    assert any("nonexistent_key_xyz" in p for p in problems)


def test_validation_detects_missing_outcome_codes() -> None:
    """An entry with no outcome codes must be flagged."""
    from telemetry.catalog import _validate_suggestions

    bad_suggestions = {
        "triage.classification": {"outcome_codes": []},
    }
    problems = _validate_suggestions(bad_suggestions)
    assert any("triage.classification" in p for p in problems)


def test_validation_detects_empty_outcome_codes_on_juris_gate() -> None:
    """juris.gate.* entries with zero outcome codes are flagged."""
    from telemetry.catalog import _validate_suggestions

    bad = {"juris.gate.is_research": {"outcome_codes": []}}
    problems = _validate_suggestions(bad)
    assert len(problems) > 0


def test_validation_detects_nonexistent_juris_gate() -> None:
    """A juris.gate.* ID whose gate key is not in check_to_section.yaml must
    produce problems — same cross-reference rule as review.check.*."""
    from telemetry.catalog import _validate_suggestions

    bad = {"juris.gate.nonexistent_gate_xyz": {"outcome_codes": ["yes", "no"]}}
    problems = _validate_suggestions(bad)
    assert len(problems) > 0
    assert any("nonexistent_gate_xyz" in p for p in problems)


def test_validation_detects_non_dict_payload() -> None:
    """A non-mapping suggestion payload must produce 'entry is not a mapping',
    not 'must have at least one outcome code' (which would be misleading)."""
    from telemetry.catalog import _validate_suggestions

    bad_suggestions: dict = {"triage.classification": "not-a-dict"}
    problems = _validate_suggestions(bad_suggestions)
    assert len(problems) > 0
    assert any("entry is not a mapping" in p for p in problems)
    assert not any("outcome code" in p for p in problems)


# ---------------------------------------------------------------------------
# Enum drift guards
# ---------------------------------------------------------------------------


def test_triage_classification_outcome_codes_match_review_types() -> None:
    """triage.classification outcome_codes must stay in sync with REVIEW_TYPES
    in src/triage/document_requirements.py. A rename or addition in either
    place will fail CI visibly."""
    from triage.document_requirements import REVIEW_TYPES

    catalog = load_catalog()
    entry = catalog.suggestions["triage.classification"]
    assert set(entry.outcome_codes) == set(REVIEW_TYPES), (
        "triage.classification outcome_codes drift from REVIEW_TYPES in "
        "triage/document_requirements.py — update suggestion_catalog.yaml "
        "or REVIEW_TYPES to agree"
    )
