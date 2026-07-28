"""Native (no-docling) PDF parsing: text, heading detection, tables."""

from __future__ import annotations

from pathlib import Path

import pytest

from parsing.native_parser import _looks_like_heading, _table_to_markdown, parse_native


def _text_pdf(path: Path, lines: list[str]) -> Path:
    """A PDF with a real text layer (not a scan)."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=letter)
    y = 720
    for line in lines:
        c.drawString(72, y, line)
        y -= 24
    c.save()
    return path


@pytest.mark.parametrize(
    "line",
    ["5.2 Risks to Subjects", "INFORMED CONSENT", "3. Study Design"],
)
def test_headings_recognised(line):
    assert _looks_like_heading(line)


@pytest.mark.parametrize(
    "line",
    [
        "The investigator will obtain consent from each subject before any study "
        "procedure is performed, as described in the protocol.",
        "",
        "see section 5.2 for details of the risks involved in this trial",
        # Table-of-contents entries are numbered and short, but are not headings.
        "7.1 STOPPING CRITERIA FOR DISCONTINUATION ......... 18",
        "1.1 Synopsis .... 4",
    ],
)
def test_body_text_is_not_a_heading(line):
    assert not _looks_like_heading(line)


def test_table_becomes_github_markdown():
    md = _table_to_markdown([["Visit", "Day"], ["Screening", "-14"], ["Dose", None]])
    lines = md.splitlines()
    assert lines[0] == "| Visit | Day |"
    assert set(lines[1]) <= set("|- ")
    assert lines[2] == "| Screening | -14 |"
    assert lines[3] == "| Dose |  |"  # None becomes empty, never the string "None"


def test_extracts_text_and_sections(tmp_path):
    pdf = _text_pdf(
        tmp_path / "protocol.pdf",
        [
            "1. Background",
            "Agent X has been studied in healthy adults.",
            "2. Risks",
            "This study is minimal risk.",
        ],
    )
    parsed = parse_native(pdf)

    assert "Agent X" in parsed.full_text_markdown
    assert "minimal risk" in parsed.full_text_markdown
    headings = [s.heading for s in parsed.sections]
    assert "1. Background" in headings
    assert "2. Risks" in headings
    body = next(s.text for s in parsed.sections if s.heading == "2. Risks")
    assert "minimal risk" in body
    assert parsed.metadata["backend"] == "native"


def test_text_before_the_first_heading_is_kept(tmp_path):
    pdf = _text_pdf(
        tmp_path / "p.pdf",
        ["Sponsor confidential draft copy.", "1. Background", "Body text here."],
    )
    parsed = parse_native(pdf)
    assert "Sponsor confidential draft copy." in parsed.full_text_markdown


def test_pages_are_recorded(tmp_path):
    pdf = _text_pdf(tmp_path / "p.pdf", ["1. Background", "Body."])
    parsed = parse_native(pdf)
    assert parsed.sections[0].page == 1


def test_unsupported_suffix_raises(tmp_path):
    bad = tmp_path / "notes.rtf"
    bad.write_text("hello")
    with pytest.raises(ValueError, match="rtf"):
        parse_native(bad)
