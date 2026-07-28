"""Native (no-docling) DOCX parsing.

DOCX matters as much as PDF here: HRP-503 protocol templates and the partner's
OneAegis application export are both .docx, and docling was handling them.
"""

from __future__ import annotations

from pathlib import Path

from docx import Document

from parsing.native_parser import parse_native


def _docx(path: Path) -> Path:
    doc = Document()
    doc.add_heading("1. Background", level=1)
    doc.add_paragraph("Agent X has been studied in healthy adults.")
    doc.add_heading("1.2 Risks", level=2)
    doc.add_paragraph("This study is minimal risk.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Visit"
    table.cell(0, 1).text = "Day"
    table.cell(1, 0).text = "Screening"
    table.cell(1, 1).text = "-14"
    doc.save(path)
    return path


def test_headings_become_sections_with_levels(tmp_path):
    parsed = parse_native(_docx(tmp_path / "protocol.docx"))
    by_heading = {s.heading: s for s in parsed.sections}
    assert by_heading["1. Background"].level == 1
    assert by_heading["1.2 Risks"].level == 2
    assert "minimal risk" in by_heading["1.2 Risks"].text


def test_tables_are_extracted(tmp_path):
    parsed = parse_native(_docx(tmp_path / "protocol.docx"))
    assert len(parsed.tables) == 1
    assert "| Visit | Day |" in parsed.tables[0].markdown
    assert parsed.tables[0].rows == 2
    assert parsed.tables[0].cols == 2


def test_full_text_and_backend_metadata(tmp_path):
    parsed = parse_native(_docx(tmp_path / "protocol.docx"))
    assert "Agent X" in parsed.full_text_markdown
    assert parsed.metadata["backend"] == "native"


def test_docx_pages_are_none(tmp_path):
    """DOCX has no fixed pagination; the field is optional for that reason."""
    parsed = parse_native(_docx(tmp_path / "protocol.docx"))
    assert all(s.page is None for s in parsed.sections)
