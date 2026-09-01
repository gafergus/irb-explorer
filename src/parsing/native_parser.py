"""Pure-Python parsing for PDF and DOCX — the backend that ships in the app.

Docling is excluded from both frozen bundles and delivered as an optional ML
pack, and that pack cannot exist for Intel Macs (docling-parse publishes no
x86_64 macOS wheel at any version). This module is what makes ingest work
there, and on Apple Silicon before the pack is installed. It produces the same
``ParsedDocument`` shape as the docling backend, so nothing downstream can tell
the difference.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import cast

from parsing import ocr
from parsing.docling_parser import ParsedDocument, Section, Table
from settings.models import ParsingSettings
from settings.store import SettingsGroup, get_group

log = logging.getLogger(__name__)

# A heading is short, and either numbered ("5.2 Risks") or Title/UPPER case.
_NUMBERED = re.compile(r"^\d+(\.\d+)*\.?\s+\S")
_MAX_HEADING_CHARS = 80
# Table-of-contents dot leaders ("7.1 Stopping Criteria ....... 18"). These are
# numbered and short, so without this they read as headings and a real
# protocol's ToC alone contributes dozens of spurious sections.
_TOC_LEADER = re.compile(r"\.{4,}")


def _looks_like_heading(line: str) -> bool:
    text = line.strip()
    if not text or len(text) > _MAX_HEADING_CHARS or text.endswith("."):
        return False
    if _TOC_LEADER.search(text):
        return False
    if _NUMBERED.match(text):
        return True
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def _heading_level(line: str) -> int:
    text = line.strip()
    if not _NUMBERED.match(text):
        return 1
    return text.split()[0].rstrip(".").count(".") + 1


def _table_to_markdown(rows: list[list[str | None]]) -> str:
    if not rows:
        return ""
    width = max(len(r) for r in rows)

    def render(row: list[str | None]) -> str:
        cells = [(c or "").replace("\n", " ").strip() for c in row]
        cells += [""] * (width - len(cells))
        return "| " + " | ".join(cells) + " |"

    body = [render(rows[0]), "| " + " | ".join(["---"] * width) + " |"]
    body += [render(r) for r in rows[1:]]
    return "\n".join(body)


def _sections_from_lines(lines: list[tuple[str, int]]) -> list[Section]:
    """Group (line, page) pairs into Sections at heading boundaries."""
    sections: list[Section] = []
    current: Section | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal current, buffer
        if current is not None:
            current.text = "\n".join(buffer).strip()
            sections.append(current)
        buffer = []

    for text, page in lines:
        if _looks_like_heading(text):
            flush()
            current = Section(level=_heading_level(text), heading=text.strip(), page=page)
        else:
            if current is None:
                # Front matter before any heading — keep it rather than drop it.
                current = Section(level=1, heading="", page=page)
            buffer.append(text)
    flush()
    return sections


def _render_markdown(sections: list[Section], tables: list[Table]) -> str:
    parts: list[str] = []
    for section in sections:
        if section.heading:
            parts.append(f"{'#' * min(section.level, 6)} {section.heading}")
        if section.text:
            parts.append(section.text)
    parts += [t.markdown for t in tables if t.markdown]
    return "\n\n".join(parts).strip()


def _pages_without_text(lines: list[tuple[str, int]], page_count: int) -> list[int]:
    """1-based pages that yielded no text layer — i.e. scans."""
    seen = {page for _text, page in lines}
    return [p for p in range(1, page_count + 1) if p not in seen]


def _run_ocr(path: Path, pages: list[int]) -> tuple[dict[int, str], bool]:
    """OCR the given 1-based pages under the configured policy.

    Returns (page -> text, truncated). Never raises: OCR is an enhancement, and
    a document must still parse when it is unavailable or disabled.
    """
    if not pages:
        return {}, False
    settings = cast(ParsingSettings, get_group(SettingsGroup.PARSING))
    if not settings.ocr_enabled or not ocr.ocr_available():
        return {}, False

    truncated = len(pages) > settings.ocr_max_pages
    selected = pages[: settings.ocr_max_pages]
    if truncated:
        log.warning(
            "OCR capped at %s of %s pages for %s (ParsingSettings.ocr_max_pages)",
            settings.ocr_max_pages,
            len(pages),
            path.name,
        )
    # ocr_pdf_pages takes 0-based indices; our page numbers are 1-based.
    recognised = ocr.ocr_pdf_pages(path, [p - 1 for p in selected])
    return {index + 1: text for index, text in recognised.items()}, truncated


def _parse_pdf(path: Path) -> ParsedDocument:
    import pdfplumber

    lines: list[tuple[str, int]] = []
    tables: list[Table] = []
    page_failures: list[int] = []

    with pdfplumber.open(str(path)) as pdf:
        page_count = len(pdf.pages)
        for page_index, page in enumerate(pdf.pages):
            page_no = page_index + 1
            try:
                text = page.extract_text() or ""
                for raw in text.splitlines():
                    if raw.strip():
                        lines.append((raw, page_no))
                for rows in page.extract_tables():
                    tables.append(
                        Table(
                            index=len(tables),
                            page=page_no,
                            rows=len(rows),
                            cols=max((len(r) for r in rows), default=0),
                            markdown=_table_to_markdown(rows),
                        )
                    )
            except Exception:  # noqa: BLE001 — one bad page must not sink the doc
                log.exception("native parse failed for page %s of %s", page_no, path)
                page_failures.append(page_no)

    # Pages with no text layer are scans; recover them with OCR, then re-sort so
    # the recovered lines sit in document order rather than at the end.
    recovered, truncated = _run_ocr(path, _pages_without_text(lines, page_count))
    for page_no, text in sorted(recovered.items()):
        for raw in text.splitlines():
            if raw.strip():
                lines.append((raw, page_no))
    lines.sort(key=lambda pair: pair[1])

    sections = _sections_from_lines(lines)
    return ParsedDocument(
        sections=sections,
        tables=tables,
        full_text_markdown=_render_markdown(sections, tables),
        metadata={
            "backend": "native",
            "page_failures": page_failures,
            "ocr_pages": sorted(recovered),
            "ocr_truncated": truncated,
        },
    )


def _docx_heading_level(style_name: str) -> int | None:
    """'Heading 2' -> 2; anything else -> None (i.e. body text)."""
    match = re.match(r"^Heading (\d+)$", style_name or "")
    return int(match.group(1)) if match else None


def _parse_docx(path: Path) -> ParsedDocument:
    from docx import Document as _Document

    document = _Document(str(path))
    sections: list[Section] = []
    current: Section | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal current, buffer
        if current is not None:
            current.text = "\n".join(buffer).strip()
            sections.append(current)
        buffer = []

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        level = _docx_heading_level(getattr(paragraph.style, "name", ""))
        if level is not None and text:
            flush()
            current = Section(level=level, heading=text, page=None)
        elif text:
            if current is None:
                current = Section(level=1, heading="", page=None)
            buffer.append(text)
    flush()

    tables: list[Table] = []
    for index, table in enumerate(document.tables):
        rows = [[cell.text for cell in row.cells] for row in table.rows]
        tables.append(
            Table(
                index=index,
                page=None,
                rows=len(rows),
                cols=max((len(r) for r in rows), default=0),
                markdown=_table_to_markdown(rows),
            )
        )

    return ParsedDocument(
        sections=sections,
        tables=tables,
        full_text_markdown=_render_markdown(sections, tables),
        # Same metadata keys as the PDF path so consumers need no special-casing.
        metadata={
            "backend": "native",
            "page_failures": [],
            "ocr_pages": [],
            "ocr_truncated": False,
        },
    )


#: ATX heading, e.g. "## Timing". Setext headings (underlined with === or ---)
#: are not matched: they cannot express depth past level 2, and no SOP export
#: this has been given uses them.
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


def _parse_markdown(path: Path) -> ParsedDocument:
    """Parse Markdown by its headings.

    The easiest of the three formats, because the structure is already stated.
    A PDF has to have its headings inferred from layout; here they are literal,
    so ``kb.chunking`` gets exactly the sections a person would quote with no
    guessing in between.

    Text appearing before the first heading is kept under an empty heading
    rather than dropped — a policy document often opens with a scope paragraph,
    and losing it would silently remove content from retrieval.
    """
    sections: list[Section] = []
    current: Section | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal current, buffer
        if current is not None:
            current.text = "\n".join(buffer).strip()
            sections.append(current)
        buffer = []

    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = _MD_HEADING.match(line)
        if match:
            flush()
            current = Section(
                level=len(match.group(1)), heading=match.group(2), page=None
            )
            continue
        if line.strip():
            if current is None:
                current = Section(level=1, heading="", page=None)
            buffer.append(line.rstrip())
        elif buffer:
            # Keep paragraph breaks; the chunker splits on them when a section
            # runs past its size budget.
            buffer.append("")
    flush()

    return ParsedDocument(
        sections=sections,
        tables=[],
        full_text_markdown=_render_markdown(sections, []),
        # Same metadata keys as the PDF and DOCX paths so consumers need no
        # special-casing.
        metadata={
            "backend": "native",
            "page_failures": [],
            "ocr_pages": [],
            "ocr_truncated": False,
        },
    )


#: Extensions `parse_native` can read. The knowledge base and the study-document
#: uploader both surface this so the file picker and the error message cannot
#: drift from what the parser actually supports.
NATIVE_SUFFIXES: tuple[str, ...] = (".pdf", ".docx", ".md", ".markdown")


def parse_native(path: Path) -> ParsedDocument:
    """Parse a PDF, DOCX or Markdown file without docling."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf(path)
    if suffix == ".docx":
        return _parse_docx(path)
    if suffix in (".md", ".markdown"):
        return _parse_markdown(path)
    raise ValueError(
        f"native parser cannot handle '{suffix}' files: {path.name}. "
        f"Supported: {', '.join(NATIVE_SUFFIXES)}"
    )
