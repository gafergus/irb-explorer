from __future__ import annotations

from pathlib import Path

import pytest

import corpus.loader as _loader_mod
from corpus.loader import (
    SectionNotFound,
    citation_label,
    clear_cache,
    list_sections,
    load_section,
    parent_section_id,
    section_id_to_filename,
)


def test_citation_label_returns_the_short_cfr_form() -> None:
    """The part before the em dash is what belongs in a parenthetical."""
    assert citation_label("45_CFR_46.116") == "45 CFR 46.116"
    assert citation_label("45_CFR_46.404") == "45 CFR 46.404"


def test_citation_label_never_returns_the_internal_id() -> None:
    """The underscore form is a lookup key and must never reach a reader."""
    for section_id in list_sections():
        label = citation_label(section_id)
        assert "_" not in label or section_id.startswith("OHRP_GUIDANCE_"), (
            f"{section_id}: label {label!r} looks like an internal ID"
        )
        assert label.strip() == label
        assert label


def test_citation_label_keeps_ohrp_titles_whole() -> None:
    """OHRP guidance has no em dash and no shorter form."""
    label = citation_label("OHRP_GUIDANCE_engagement")
    assert label.startswith("OHRP Guidance:")
    assert "Engagement of Institutions" in label


def test_citation_label_resolves_subsections_to_the_parent() -> None:
    assert citation_label("45_CFR_46.111(a)(1)") == citation_label("45_CFR_46.111")


def test_citation_label_raises_on_unknown_section() -> None:
    """An unresolvable citation is hard constraint #1's problem, not a fallback."""
    with pytest.raises(SectionNotFound):
        citation_label("45_CFR_99.999")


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


# ---------------------------------------------------------------------------
# OHRP guidance documents (A2-approved set, 2026-06-10)
# ---------------------------------------------------------------------------


def test_load_ohrp_engagement_guidance() -> None:
    section = load_section("OHRP_GUIDANCE_engagement")
    assert section.section_id == "OHRP_GUIDANCE_engagement"
    assert section.citation == (
        "OHRP Guidance: Engagement of Institutions in Human Subjects Research (2008)"
    )
    assert section.version.startswith("ohrp-")
    assert section.source_url.startswith("https://www.hhs.gov/ohrp/")
    assert section.retrieved is not None
    # Distinctive language from the real 2008 guidance.
    assert "obtain the informed consent of human subjects" in section.body
    assert "Institutions Not Engaged in Human Subjects Research" in section.body


def test_load_ohrp_informed_consent_faq() -> None:
    section = load_section("OHRP_GUIDANCE_informed_consent_faq")
    assert section.section_id == "OHRP_GUIDANCE_informed_consent_faq"
    assert section.citation == "OHRP Guidance: Informed Consent FAQs"
    assert section.version.startswith("ohrp-")
    assert section.source_url.startswith("https://www.hhs.gov/ohrp/")
    assert "What are the basic elements of informed consent?" in section.body


def test_load_ohrp_vulnerable_populations_faq() -> None:
    section = load_section("OHRP_GUIDANCE_vulnerable_populations_faq")
    assert section.section_id == "OHRP_GUIDANCE_vulnerable_populations_faq"
    assert section.version.startswith("ohrp-")
    assert section.source_url.startswith("https://www.hhs.gov/ohrp/")
    # Anchor on stable structural signals rather than cosmetic nav-link labels
    # that HHS may rename in a site reorganisation:
    #   - the section_id/citation fields come from our frontmatter (immutable)
    #   - URL slugs embedded in the page links are durable identifiers
    #   - the intro sentence is regulatory boilerplate unchanged since 2009
    assert section.citation == "OHRP Guidance: Frequently Asked Questions (index)"
    assert "children-research" in section.body or "children" in section.body.lower()
    assert "prisoner-research" in section.body or "prisoner" in section.body.lower()
    # Intro boilerplate present on every version of the FAQ index page.
    assert "OHRP's current thinking" in section.body


def test_ohrp_index_raises_on_duplicate_section_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_ohrp_index must raise ValueError naming both files when two .md files
    in the OHRP guidance directory declare the same section_id."""
    frontmatter = (
        '---\n'
        'section_id: "OHRP_GUIDANCE_duplicate"\n'
        'citation: "Test duplicate citation"\n'
        'version: "ohrp-2026-01-01"\n'
        'source_url: "https://www.hhs.gov/ohrp/test"\n'
        'retrieved: "2026-01-01"\n'
        '---\n'
        '# Test\n\nBody text.\n'
    )
    (tmp_path / "alpha.md").write_text(frontmatter)
    (tmp_path / "beta.md").write_text(frontmatter)

    monkeypatch.setattr(_loader_mod, "OHRP_DIR", tmp_path)
    clear_cache()
    try:
        with pytest.raises(ValueError, match="duplicate section_id"):
            load_section("OHRP_GUIDANCE_duplicate")
    finally:
        # Restore cache so subsequent tests see the real corpus.
        clear_cache()
        monkeypatch.undo()


def test_unknown_ohrp_id_raises() -> None:
    with pytest.raises(SectionNotFound):
        load_section("OHRP_GUIDANCE_nonexistent")


def test_list_sections_includes_ohrp_guidance() -> None:
    ids = list_sections()
    assert "OHRP_GUIDANCE_engagement" in ids
    assert "OHRP_GUIDANCE_informed_consent_faq" in ids
    assert "OHRP_GUIDANCE_vulnerable_populations_faq" in ids
