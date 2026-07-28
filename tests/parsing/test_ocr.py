"""Apple Vision OCR for PDF pages with no text layer."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from parsing import ocr


def _scanned_pdf(path: Path, lines: list[str]) -> Path:
    """An image-only PDF — the shape a scanned protocol arrives in."""
    img = Image.new("RGB", (1275, 1650), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    for i, line in enumerate(lines):
        draw.text((90, 140 + i * 70), line, fill="black", font=font)
    img.save(path, "PDF", resolution=150)
    return path


needs_vision = pytest.mark.skipif(
    not ocr.ocr_available(), reason="Apple Vision OCR unavailable on this host"
)


@needs_vision
def test_reads_text_from_an_image_only_page(tmp_path):
    pdf = _scanned_pdf(tmp_path / "scan.pdf", ["Protocol Number: 2026-0417"])
    result = ocr.ocr_pdf_pages(pdf, [0])
    assert "2026-0417" in result[0]


@needs_vision
def test_only_requested_pages_are_processed(tmp_path):
    pdf = _scanned_pdf(tmp_path / "scan.pdf", ["Page one text"])
    assert list(ocr.ocr_pdf_pages(pdf, [0])) == [0]
    assert ocr.ocr_pdf_pages(pdf, []) == {}


def test_unavailable_ocr_returns_empty_rather_than_raising(tmp_path, monkeypatch):
    """A non-macOS host must degrade to text-only, not crash the parse."""
    monkeypatch.setattr(ocr, "ocr_available", lambda: False)
    pdf = _scanned_pdf(tmp_path / "scan.pdf", ["anything"])
    assert ocr.ocr_pdf_pages(pdf, [0]) == {}


def test_a_failing_page_does_not_sink_the_others(tmp_path, monkeypatch):
    if not ocr.ocr_available():
        pytest.skip("Apple Vision OCR unavailable on this host")
    pdf = _scanned_pdf(tmp_path / "scan.pdf", ["Page one text"])

    calls = {"n": 0}
    real = ocr._recognize

    def flaky(image):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("Vision blew up")
        return real(image)

    monkeypatch.setattr(ocr, "_recognize", flaky)
    result = ocr.ocr_pdf_pages(pdf, [0, 0])
    assert 0 in result  # second attempt succeeded; the first was swallowed
