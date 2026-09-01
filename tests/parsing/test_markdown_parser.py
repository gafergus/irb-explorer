"""Markdown as a knowledge-base source format.

An office's SOPs do not always arrive as a PDF. They are often kept in a wiki
or a repo and exported as Markdown, and until now `parse_native` refused them:

    ValueError: native parser cannot handle '.md' files

That refusal surfaced as a failed ingest with no route forward, for a format
that is *easier* to read than the PDF we already accept — the headings are
already explicit, so the chunker gets exactly the structure it wants without
any layout guessing.

Sections are split on ATX headings (`#`, `##`, …) because `kb.chunking` treats
one section as one retrievable passage, and a heading is the unit a person
would quote.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from parsing.native_parser import parse_native

SOP = """\
# Continuing Review

Studies are reviewed at least annually.

## Timing

The board sets the interval at approval.
Reminders go out 60 days ahead.

## Lapses

A lapse stops all research activity.

# Reportable New Information

Report within five business days.
"""


@pytest.fixture
def sop_file(tmp_path: Path) -> Path:
    p = tmp_path / "sops.md"
    p.write_text(SOP)
    return p


def test_markdown_is_accepted_at_all(sop_file: Path):
    doc = parse_native(sop_file)
    assert doc.sections, "a markdown file must produce sections"


def test_headings_become_section_headings(sop_file: Path):
    doc = parse_native(sop_file)
    assert [s.heading for s in doc.sections] == [
        "Continuing Review",
        "Timing",
        "Lapses",
        "Reportable New Information",
    ]


def test_heading_depth_is_preserved(sop_file: Path):
    """`##` is a sub-section of `#`; chunking and display both use the level."""
    doc = parse_native(sop_file)
    assert [s.level for s in doc.sections] == [1, 2, 2, 1]


def test_body_text_lands_under_its_own_heading(sop_file: Path):
    doc = parse_native(sop_file)
    by_heading = {s.heading: s.text for s in doc.sections}
    assert "at least annually" in by_heading["Continuing Review"]
    assert "60 days ahead" in by_heading["Timing"]
    assert "stops all research activity" in by_heading["Lapses"]
    # Text must not leak across a heading boundary.
    assert "60 days" not in by_heading["Continuing Review"]


def test_text_before_any_heading_is_not_lost(tmp_path: Path):
    p = tmp_path / "preamble.md"
    p.write_text("This policy applies to all staff.\n\n# Scope\n\nEveryone.\n")
    doc = parse_native(p)
    assert "applies to all staff" in doc.full_text_markdown


def test_metadata_matches_the_other_formats(sop_file: Path):
    """Consumers must not have to special-case the source format."""
    doc = parse_native(sop_file)
    assert doc.metadata["backend"] == "native"
    assert doc.metadata["ocr_pages"] == []
    assert doc.metadata["ocr_truncated"] is False


def test_an_unsupported_format_still_says_so(tmp_path: Path):
    p = tmp_path / "notes.rtf"
    p.write_text("hello")
    with pytest.raises(ValueError, match="cannot handle"):
        parse_native(p)
