"""FDA regulation (21 CFR) in the pinned corpus.

Added 2026-08-15 under SME ask 2.3: FDA regulation applies "any time an FDA
regulated product is under study", and the checks run "in tandem with the HHS
regulations". These tests pin all three halves of that: the text resolves, the
registry attaches it to the right checks, and it rides ALONGSIDE 45 CFR 46
rather than replacing it.
"""

from __future__ import annotations

import pytest

from corpus.check_mapping import load_check_mapping, validate_mapping
from corpus.loader import (
    SectionNotFound,
    citation_label,
    list_sections,
    load_section,
    parent_section_id,
    section_dir_and_filename,
)
from review.routing import fda_framework_for
from review.runner import _load_regulation_block

# The four parts the SME named.
FDA_PART_IDS = ["21_CFR_50", "21_CFR_56", "21_CFR_312", "21_CFR_812"]


@pytest.mark.parametrize(
    "section_id",
    [
        "21_CFR_56.111",  # the mirrored approval criteria
        "21_CFR_50.20",  # general requirements for informed consent
        "21_CFR_50.25",  # elements of informed consent
        "21_CFR_50.27",  # documentation of informed consent
        "21_CFR_312.2",  # IND applicability / exemption
        "21_CFR_812.2",  # IDE applicability
        "21_CFR_812.3",  # definitions, incl. significant risk device
    ],
)
def test_named_fda_sections_resolve(section_id):
    section = load_section(section_id)
    assert section.section_id == section_id
    assert section.body.strip()


@pytest.mark.parametrize("part_id", FDA_PART_IDS)
def test_whole_part_citations_resolve_to_an_index(part_id):
    """The SME cites FDA parts as wholes ("21 CFR 312", "21 CFR 812"), so a
    part-level ID must resolve. It resolves to an INDEX, not to a
    concatenation of the part — a check must still cite a section for
    anything it asserts, and a 60-section part would flood the prompt."""
    section = load_section(part_id)
    assert "part index, not regulation text" in section.body
    assert "## Sections" in section.body


def test_fda_subsection_ids_collapse_to_their_parent():
    assert parent_section_id("21_CFR_50.25(a)(1)") == "21_CFR_50.25"
    assert parent_section_id("21_CFR_312") == "21_CFR_312"


def test_fda_filename_mapping():
    directory, filename = section_dir_and_filename("21_CFR_56.111")
    assert directory.name == "cfr_21"
    assert filename == "56_111.md"
    # ...and the Common Rule still lands in its own directory.
    directory, filename = section_dir_and_filename("45_CFR_46.111(a)(1)")
    assert directory.name == "cfr_45_46"
    assert filename == "46_111.md"


def test_citation_label_renders_the_fda_short_form():
    """The internal ID must never reach a letter or a finding."""
    assert citation_label("21_CFR_56.111") == "21 CFR 56.111"
    assert citation_label("21_CFR_50.25") == "21 CFR 50.25"
    assert "_" not in citation_label("21_CFR_812.3")


def test_unknown_fda_section_raises():
    with pytest.raises(SectionNotFound):
        load_section("21_CFR_56.999")


def test_list_sections_spans_both_titles():
    ids = list_sections()
    assert "45_CFR_46.111" in ids
    assert "21_CFR_56.111" in ids
    # the _meta.yaml sidecar is not a section
    assert not any(i.startswith("_") for i in ids)


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------


CHECKS_111 = [
    "risks_minimized",
    "risks_reasonable_to_benefits",
    "equitable_selection",
    "informed_consent",
    "documentation_of_consent",
    "data_monitoring",
    "privacy_confidentiality",
    "vulnerable_populations_protections",
]


@pytest.mark.parametrize("check_id", CHECKS_111)
def test_every_111_check_mirrors_to_21_cfr_56_111(check_id):
    """SME ask 2.3: "the HHS approval criteria are mirrored at 21 CFR 56"."""
    entry = load_check_mapping()[check_id]
    for framework in ("drug", "device"):
        assert "21_CFR_56.111" in entry.fda_citations[framework]


@pytest.mark.parametrize("check_id", ["informed_consent", "documentation_of_consent"])
def test_consent_checks_carry_the_fda_consent_requirements(check_id):
    """SME ask 2.3: "21 CFR 50 include the FDA's informed consent
    requirements"."""
    entry = load_check_mapping()[check_id]
    for framework in ("drug", "device"):
        cites = entry.fda_citations[framework]
        assert "21_CFR_50.20" in cites
        assert "21_CFR_50.25" in cites
        assert "21_CFR_50.27" in cites


@pytest.mark.parametrize("check_id", CHECKS_111)
def test_drug_and_device_frameworks_are_distinguished(check_id):
    """SME ask 2.3: "The tool should be able to distinguish between
    drug-specific regulations (21 CFR 312) and device-specific regulations
    (21 CFR 812)"."""
    entry = load_check_mapping()[check_id]
    assert "21_CFR_312" in entry.fda_citations["drug"]
    assert "21_CFR_812" not in entry.fda_citations["drug"]
    assert "21_CFR_812" in entry.fda_citations["device"]
    assert "21_CFR_312" not in entry.fda_citations["device"]


def test_fda_citations_are_validated_like_any_other():
    """Hard constraint #1 does not soften for a second CFR title."""
    result = validate_mapping()
    assert result.ok, result.missing
    # The count includes the FDA citations, not only the 45 CFR ones.
    assert result.checked_citations > sum(
        len(e.citations) for e in load_check_mapping().values()
    )


# --------------------------------------------------------------------------
# Injection — in tandem, never instead
# --------------------------------------------------------------------------


def test_fda_framework_routing():
    assert fda_framework_for("convened_drug") == "drug"
    assert fda_framework_for("expedited_device") == "device"
    assert fda_framework_for("convened_other") is None
    assert fda_framework_for("exempt") is None


def test_drug_review_injects_both_titles():
    sections, text = _load_regulation_block("risks_minimized", "drug")
    assert "45_CFR_46.111(a)(1)" in sections  # HHS still there...
    assert "21_CFR_56.111" in sections  # ...with FDA alongside
    assert "21_CFR_312" in sections
    assert "45 CFR 46.111" in text
    assert "21 CFR 56.111" in text


def test_device_review_injects_812_not_312():
    sections, _ = _load_regulation_block("risks_minimized", "device")
    assert "21_CFR_812" in sections
    assert "21_CFR_312" not in sections


def test_non_fda_review_injects_only_45_cfr():
    sections, text = _load_regulation_block("risks_minimized", None)
    assert sections == ["45_CFR_46.111(a)(1)"]
    assert "21 CFR" not in text


def test_hhs_regulation_comes_first_in_the_block():
    """Ordering is not cosmetic: 45 CFR 46 is the framework the determination
    rests on, and the FDA text runs alongside it."""
    _, text = _load_regulation_block("informed_consent", "drug")
    assert text.index("45 CFR 46.111") < text.index("21 CFR 56.111")


def test_duplicate_parent_sections_are_injected_once():
    """`limited_irb_review` cites both § 46.111(a)(7) and (a)(8); both resolve
    to the same file, and the body must appear once."""
    _, text = _load_regulation_block("limited_irb_review", None)
    assert text.count("# § 46.111") == 1
