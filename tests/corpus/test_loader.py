from __future__ import annotations

import pytest

from corpus.loader import (
    SectionNotFound,
    list_sections,
    load_section,
    parent_section_id,
    section_id_to_filename,
)


def test_load_known_section_returns_real_text() -> None:
    section = load_section("45_CFR_46.111")
    assert section.section_id == "45_CFR_46.111"
    assert section.section_number == "46.111"
    assert section.subpart == "A"
    assert section.version.startswith("ecfr-")
    assert section.source_url.startswith("https://www.ecfr.gov/")
    # The 46.111 text is well-known — assert distinctive language is present.
    assert "Risks to subjects are minimized" in section.body
    assert "Selection of subjects is equitable" in section.body


def test_subsection_id_resolves_to_parent() -> None:
    """46.111(a)(1) is a subsection — file is the parent 46.111."""
    parent = load_section("45_CFR_46.111")
    sub = load_section("45_CFR_46.111(a)(1)")
    assert sub.section_id == parent.section_id
    assert sub.body == parent.body


def test_unknown_section_raises() -> None:
    with pytest.raises(SectionNotFound):
        load_section("45_CFR_46.999")


def test_malformed_id_raises() -> None:
    with pytest.raises(SectionNotFound):
        load_section("not_a_real_id")


def test_list_sections_includes_46_111_and_104_and_110() -> None:
    """The triage and 46.111 checklist depend on these specifically."""
    ids = list_sections()
    assert "45_CFR_46.111" in ids
    assert "45_CFR_46.110" in ids
    assert "45_CFR_46.104" in ids
    assert len(ids) >= 24, f"expected at least Subpart A (~24 sections); got {len(ids)}"


def test_parent_section_id_strips_subsections() -> None:
    assert parent_section_id("45_CFR_46.111(a)(1)") == "45_CFR_46.111"
    assert parent_section_id("45_CFR_46.111(b)") == "45_CFR_46.111"
    assert parent_section_id("45_CFR_46.111") == "45_CFR_46.111"


def test_filename_mapping() -> None:
    assert section_id_to_filename("45_CFR_46.111") == "46_111.md"
    assert section_id_to_filename("45_CFR_46.111(a)(1)") == "46_111.md"
