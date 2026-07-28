"""OCR policy inside the native PDF parser."""

from __future__ import annotations

from pathlib import Path

import pytest

from parsing import native_parser
from settings.models import ParsingSettings
from settings.store import SettingsGroup, set_group


def _scanned_pdf(path: Path, pages: int = 1) -> Path:
    """An image-only PDF — no text layer, so OCR is the only way in."""
    from PIL import Image, ImageDraw, ImageFont

    images = []
    for n in range(pages):
        img = Image.new("RGB", (1275, 1650), "white")
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 34)
        except OSError:
            font = ImageFont.load_default()
        draw.text((90, 140), f"Scanned page {n + 1} content", fill="black", font=font)
        images.append(img)
    images[0].save(path, "PDF", resolution=150, save_all=True, append_images=images[1:])
    return path


def _text_pdf(path: Path) -> Path:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=letter)
    c.drawString(72, 720, "1. Background")
    c.save()
    return path


def test_pages_without_a_text_layer_are_ocred(tmp_path, monkeypatch):
    monkeypatch.setattr(native_parser.ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(
        native_parser.ocr,
        "ocr_pdf_pages",
        lambda p, pages, **kw: {i: "RECOVERED" for i in pages},
    )
    parsed = native_parser.parse_native(_scanned_pdf(tmp_path / "scan.pdf"))
    assert "RECOVERED" in parsed.full_text_markdown
    assert parsed.metadata["ocr_pages"] == [1]


def test_pages_with_text_are_never_reocred(tmp_path, monkeypatch):
    called = {"n": 0}

    def spy(path, pages, **kw):
        called["n"] += 1
        return {}

    monkeypatch.setattr(native_parser.ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(native_parser.ocr, "ocr_pdf_pages", spy)
    parsed = native_parser.parse_native(_text_pdf(tmp_path / "text.pdf"))
    assert parsed.metadata["ocr_pages"] == []
    assert called["n"] == 0


def test_ocr_can_be_disabled(tmp_path, monkeypatch):
    set_group(SettingsGroup.PARSING, ParsingSettings(ocr_enabled=False))
    monkeypatch.setattr(native_parser.ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(
        native_parser.ocr,
        "ocr_pdf_pages",
        lambda p, pages, **kw: {i: "SHOULD NOT APPEAR" for i in pages},
    )
    parsed = native_parser.parse_native(_scanned_pdf(tmp_path / "scan.pdf"))
    assert "SHOULD NOT APPEAR" not in parsed.full_text_markdown
    assert parsed.metadata["ocr_pages"] == []


def test_cap_truncates_and_records_it(tmp_path, monkeypatch):
    set_group(SettingsGroup.PARSING, ParsingSettings(ocr_max_pages=2))
    monkeypatch.setattr(native_parser.ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(
        native_parser.ocr, "ocr_pdf_pages", lambda p, pages, **kw: {i: "OCR" for i in pages}
    )
    parsed = native_parser.parse_native(_scanned_pdf(tmp_path / "scan.pdf", pages=4))
    assert len(parsed.metadata["ocr_pages"]) == 2
    assert parsed.metadata["ocr_truncated"] is True


def test_no_truncation_flag_when_under_the_cap(tmp_path, monkeypatch):
    set_group(SettingsGroup.PARSING, ParsingSettings(ocr_max_pages=10))
    monkeypatch.setattr(native_parser.ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(
        native_parser.ocr, "ocr_pdf_pages", lambda p, pages, **kw: {i: "OCR" for i in pages}
    )
    parsed = native_parser.parse_native(_scanned_pdf(tmp_path / "scan.pdf", pages=2))
    assert parsed.metadata["ocr_truncated"] is False


def test_real_ocr_recovers_a_scanned_page(tmp_path):
    """End-to-end through Apple Vision, no monkeypatching."""
    if not native_parser.ocr.ocr_available():
        pytest.skip("Apple Vision OCR unavailable on this host")
    set_group(SettingsGroup.PARSING, ParsingSettings())
    parsed = native_parser.parse_native(_scanned_pdf(tmp_path / "scan.pdf"))
    assert "Scanned page 1" in parsed.full_text_markdown
    assert parsed.metadata["ocr_pages"] == [1]
