"""OCR for PDF pages that carry no text layer, via the macOS Vision framework.

Deliberately NOT tesseract and NOT torch: ``ocrmac`` wraps Apple's on-device
Vision API, so this adds no external binary and no ML stack — the two things
that make the docling pack unshippable on Intel Macs.

This is distinct from ``parsing/vision_fallback.py``, which is the Phase-4
*LLM*-vision router for low-confidence regions.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Rendering DPI for OCR. 200 is the accuracy/size knee for body text; higher
# mostly costs memory.
DEFAULT_DPI = 200


@cache
def ocr_available() -> bool:
    """True when Apple Vision OCR can run in this process."""
    try:
        import ocrmac.ocrmac  # noqa: F401
        import pypdfium2  # noqa: F401
    except Exception:  # noqa: BLE001 — any import failure means "no OCR here"
        return False
    return True


def _recognize(image: Any) -> str:
    """Run Vision on one PIL image and join the recognised lines."""
    from ocrmac import ocrmac as _ocrmac

    annotations = _ocrmac.OCR(image).recognize()
    return "\n".join(text for text, _conf, _box in annotations)


def ocr_pdf_pages(
    path: Path,
    page_numbers: Sequence[int],
    *,
    dpi: int = DEFAULT_DPI,
) -> dict[int, str]:
    """OCR the given 0-based pages of a PDF.

    Returns page index → recognised text. Pages that fail are logged and
    omitted rather than failing the whole document, and an unavailable OCR
    stack yields ``{}`` so callers degrade to text-only extraction.
    """
    if not page_numbers or not ocr_available():
        return {}

    import pypdfium2

    out: dict[int, str] = {}
    scale = dpi / 72
    pdf = pypdfium2.PdfDocument(str(path))
    try:
        for index in page_numbers:
            try:
                image = pdf[index].render(scale=scale).to_pil()
                text = _recognize(image).strip()
            except Exception:  # noqa: BLE001 — isolate per page
                log.exception("OCR failed for page %s of %s", index, path)
                continue
            if text:
                out[index] = text
    finally:
        pdf.close()
    return out
