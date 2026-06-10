from __future__ import annotations

from corpus.check_mapping import load_check_mapping, validate_mapping


def test_every_citation_resolves() -> None:
    """Hard guard for design.md §3.3: every cited section ID in
    check_to_section.yaml must resolve to a real corpus file."""
    result = validate_mapping()
    assert result.ok, f"unresolved citations: {result.missing}"
    assert result.checked_citations > 0


def test_critical_checks_present() -> None:
    """The 46.111 checklist runner depends on these specific check IDs being
    in the mapping. Renames here cascade into checks/cfr_46_111.py — keep them
    aligned."""
    mapping = load_check_mapping()
    required = {
        "is_research",
        "human_subjects",
        "institution_engaged",
        "risks_minimized",
        "risks_reasonable_to_benefits",
        "equitable_selection",
        "informed_consent",
        "documentation_of_consent",
        "data_monitoring",
        "privacy_confidentiality",
        "vulnerable_populations_protections",
        "exempt_eligibility",
        "expedited_eligibility",
        "subpart_b_applicability",
        "subpart_c_applicability",
        "subpart_d_applicability",
    }
    missing = required - set(mapping.keys())
    assert not missing, f"check_to_section.yaml missing required checks: {missing}"


def test_46_111_a_1_cited_by_risks_minimized() -> None:
    mapping = load_check_mapping()
    assert "45_CFR_46.111(a)(1)" in mapping["risks_minimized"].citations


def test_jurisdictional_gate_citations() -> None:
    """The A1-signed Stage 2 gate citation list, exactly."""
    mapping = load_check_mapping()
    assert mapping["is_research"].citations == ["45_CFR_46.102(l)"]
    assert mapping["human_subjects"].citations == ["45_CFR_46.102(e)"]
    assert mapping["institution_engaged"].citations == ["OHRP_GUIDANCE_engagement"]
