import inspect
import threading
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class Section(BaseModel):
    level: int
    heading: str
    text: str = ""
    page: int | None = None


class Table(BaseModel):
    index: int
    page: int | None = None
    rows: int = 0
    cols: int = 0
    markdown: str = ""
    caption: str | None = None


class ParsedDocument(BaseModel):
    """Source-agnostic representation produced by the Docling primary path.

    Per-region confidence is reserved for the Phase 4 vision fallback router; for
    now the field is present but empty.
    """

    sections: list[Section] = Field(default_factory=list)
    tables: list[Table] = Field(default_factory=list)
    full_text_markdown: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    region_confidence: dict[str, float] = Field(default_factory=dict)

    def section_titles(self) -> list[str]:
        return [s.heading for s in self.sections]


#: One document through docling's layout model at a time.
#:
#: Each upload queues its own FastAPI BackgroundTask, and Starlette runs a
#: sync background task in a threadpool -- so adding two documents to a study
#: gives two concurrent `parse_pdf` calls. Docling's layout model
#: (`rt_detr_v2`) goes through TorchDynamo on first use, and two threads
#: entering that compile do not both come out: reproduced 2026-09-06 with the
#: real Tulane pair, where the consent form finished in 36.8s and the
#: application thread was still alive at 300s having parsed in 45s on its own.
#:
#: Serialising costs nothing worth having. Parsing is CPU-bound on one shared
#: model, so the two calls were never going to run faster together -- they were
#: only going to deadlock together.
_DOCLING_LOCK = threading.Lock()


#: docling escapes its markdown output by default, and a consent form is the
#: worst case for it: `____` -- how every signature line and fill-in blank is
#: written -- comes out as `\_\_\_\_`, 453 times in a single real ICF. `>1mm`
#: comes out as `&gt;1mm`. Both are docling rendering *markdown*, and nothing
#: downstream wants markdown: the text goes to a model, to a de-identifier, and
#: into evidence excerpts an analyst expects to highlight in the source PDF.
#:
#: Asked for by name rather than assumed, because two docling versions ship --
#: 2.120.2 in the Apple Silicon pack, 2.73.1 in the Intel build, which has no
#: newer wheel -- and an unknown keyword is a TypeError that would take parsing
#: down entirely. `parsing.normalize` undoes both artefacts anyway, so on a
#: docling that lacks these flags the text still comes out right; this just
#: stops the damage being done in the first place.
_PREFERRED_MARKDOWN_KWARGS: dict[str, bool] = {
    "escape_html": False,
    "escape_underscores": False,
}


@cache
def _supported_markdown_kwargs(export: object) -> tuple[str, ...]:
    try:
        accepted = inspect.signature(export).parameters  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ()
    return tuple(k for k in _PREFERRED_MARKDOWN_KWARGS if k in accepted)


def _markdown_kwargs(doc: Any) -> dict[str, bool]:
    export = doc.export_to_markdown
    # Cache on the underlying function, not the bound method: a bound method is
    # a fresh object per document and would never hit the cache.
    supported = _supported_markdown_kwargs(getattr(export, "__func__", export))
    return {k: _PREFERRED_MARKDOWN_KWARGS[k] for k in supported}


def parse_pdf(path: Path) -> ParsedDocument:
    """Parse a PDF (or DOCX) using Docling's DocumentConverter.

    Returns a Pydantic ParsedDocument; safe to JSON-serialize and persist. The
    conversion happens in-process — Docling's first call downloads model weights,
    so cold starts are slow. Cached after that.
    """
    # Imported lazily so the dev shell can boot without docling installed yet.
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import SectionHeaderItem, TableItem, TextItem

    # See _DOCLING_LOCK: concurrent callers deadlock in the layout model's
    # torch compile. The lock covers the conversion only -- everything after
    # it is plain Python over the returned document and is safe in parallel.
    with _DOCLING_LOCK:
        converter = DocumentConverter()
        result = converter.convert(str(path))
    doc = result.document

    sections: list[Section] = []
    current_section: Section | None = None
    body_buffer: list[str] = []

    for item, level in doc.iterate_items():
        if isinstance(item, SectionHeaderItem):
            if current_section is not None:
                current_section.text = "\n".join(body_buffer).strip()
                sections.append(current_section)
                body_buffer = []
            current_section = Section(
                level=level,
                heading=item.text.strip(),
                page=_first_page(item),
            )
        elif isinstance(item, TextItem):
            body_buffer.append(item.text)

    if current_section is not None:
        current_section.text = "\n".join(body_buffer).strip()
        sections.append(current_section)

    tables: list[Table] = []
    for idx, t in enumerate(doc.tables):
        if not isinstance(t, TableItem):
            continue
        try:
            md = t.export_to_markdown(doc=doc)
        except Exception:
            md = ""
        rows, cols = _table_shape(t)
        tables.append(
            Table(
                index=idx,
                page=_first_page(t),
                rows=rows,
                cols=cols,
                markdown=md,
                caption=_caption_text(t, doc),
            )
        )

    return ParsedDocument(
        sections=sections,
        tables=tables,
        full_text_markdown=doc.export_to_markdown(**_markdown_kwargs(doc)),
        metadata={"docling_status": str(result.status)},
    )


def _first_page(item: Any) -> int | None:
    prov = getattr(item, "prov", None)
    if not prov:
        return None
    first = prov[0]
    return getattr(first, "page_no", None)


def _table_shape(table: Any) -> tuple[int, int]:
    data = getattr(table, "data", None)
    if data is None:
        return (0, 0)
    return (
        getattr(data, "num_rows", 0) or 0,
        getattr(data, "num_cols", 0) or 0,
    )


def _caption_text(table: Any, doc: Any) -> str | None:
    fn = getattr(table, "caption_text", None)
    if callable(fn):
        try:
            text = fn(doc)
            return text or None
        except Exception:
            return None
    return None
