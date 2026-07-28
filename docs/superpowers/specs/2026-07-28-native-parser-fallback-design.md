# Native parser fallback — design

**Date:** 2026-07-28
**Status:** approved, pending implementation
**Motivation:** Intel Macs cannot parse documents at all today, which makes the
product unusable for an SME on that hardware.

## Problem

`parsing/docling_parser.parse_pdf` is the only parser. It lazily imports
`docling.document_converter`, and the docling/torch stack is listed in the
PyInstaller spec's `excludes` for **both** shipped apps — it is delivered only
as an optional ML pack.

That pack cannot exist for Intel. `docling-parse` (a C++ extension) publishes no
macOS x86_64 wheel at any version, and PyTorch's last Intel-Mac build was 2.2.2;
a Rosetta source build of `docling-parse` fails. `scripts/build_intel_app.sh`
already excludes the stack for the same reason.

Consequence: on Intel (and on Apple Silicon before the pack is installed) every
uploaded PDF/DOCX lands in `ParseStatus.FAILED`. The failure is graceful —
`pipeline.parse_document_task` catches it and records `parse_error` — but no
text is produced, so de-identification and Stages 2/3/4 have nothing to run on.

`full_text_markdown` is the load-bearing field: `pipeline.py` derives the
de-identification input from it, and every downstream stage consumes the
de-identified text. `sections` and `tables` feed `parsing/schedule_tables.py`
and the audit counts.

## Goal

Documents parse on every Mac, with or without docling. Docling remains the
preferred backend wherever it is installed; existing Apple Silicon behaviour is
unchanged.

## Feasibility (verified 2026-07-28, not assumed)

Every dependency has a macOS x86_64 wheel:

| package | Intel wheel |
| --- | --- |
| `pdfplumber` | pure Python |
| `pdfminer.six` | pure Python |
| `pypdfium2` | `macosx_11_0_x86_64` |
| `ocrmac` | pure Python |
| `python-docx` | pure Python |
| `pyobjc-framework-Vision` | universal2 |
| `Pillow` | `macosx_10_13_x86_64` |

Measured on a real fixture — `tests/fixtures/protocols/NCT04650555_BIO300.pdf`,
53 pages: **125,444 characters and 18 tables in 1.8 s**.

OCR measured on a synthetic image-only PDF: Apple Vision returned all 4 lines at
confidence 1.00. `ocrmac` wraps the macOS Vision framework, so OCR needs **no
tesseract binary and no torch** — the two things that made docling unshippable.

## Architecture

Three new modules under `src/parsing/`, each with one purpose:

| module | responsibility |
| --- | --- |
| `router.py` | `parse_document(path) -> ParsedDocument`. Resolves the backend and delegates. The single entry point `pipeline.py` calls. |
| `native_parser.py` | `parse_native(path) -> ParsedDocument`. Dispatches by suffix: `.pdf` → pdfplumber, `.docx` → python-docx. |
| `ocr.py` | `ocr_pdf_pages(path, page_numbers) -> dict[int, str]`. Apple Vision via `ocrmac`; guarded import; no-op off macOS. |

`docling_parser.parse_pdf` is unchanged and becomes simply "the docling
backend". `pipeline.parse_document_task` switches its import to
`parsing.router.parse_document`.

### Backend resolution

`router.resolve_backend()` returns `"docling" | "native"`:

1. explicit `ParsingSettings.backend` when it is `docling` or `native`;
2. otherwise (`auto`, the default) `docling` when `importlib.util.find_spec("docling")`
   resolves, else `native`.

Selecting `docling` explicitly when it is absent is an error surfaced through the
normal parse-failure path, not a silent downgrade — an operator who forced a
backend should learn that it is missing.

### PDF flow (native)

1. `pdfplumber.open(path)`; per page `extract_text()` and `extract_tables()`.
2. Pages whose extracted text is empty after stripping are collected and sent to
   `ocr.ocr_pdf_pages`, which renders each via `pypdfium2` at 200 DPI and runs
   Apple Vision. Pages that already have a text layer are never re-OCR'd.
3. Headings are detected heuristically (numbered prefixes such as `5.2`, short
   lines, ALL-CAPS lines) to populate `Section(level, heading, text, page)`.
   Text before the first heading becomes a leading untitled section so no content
   is dropped.
4. Tables become `Table(index, page, rows, cols, markdown)` with a
   GitHub-flavoured markdown body.
5. `full_text_markdown` is assembled from headings (`#`-prefixed), body text, and
   table markdown in document order.

### DOCX flow (native)

`python-docx`: paragraphs with a `Heading N` style open a new `Section` at level
`N`; other paragraphs append to the current section's text. `document.tables`
become `Table` entries with markdown bodies. `page` is `None` — DOCX has no
fixed pagination, and the field is already optional.

### OCR policy and settings

New `ParsingSettings` group in the existing Fernet-encrypted settings store
(`src/settings/`), read through `settings/store.py` like every other group:

| field | default | purpose |
| --- | --- | --- |
| `backend` | `auto` | `auto` / `docling` / `native` |
| `ocr_enabled` | `true` | master switch for the Vision path |
| `ocr_max_pages` | `50` | max pages **OCR'd** per document (pages with a text layer are uncapped) |

The cap exists because OCR costs roughly 1–3 s/page: a 300-page scan would
otherwise occupy a background task for many minutes. When the cap truncates, the
document still parses and the truncation is recorded — never silent.

### Provenance

`ParsedDocument.metadata` carries `{"backend", "ocr_pages", "ocr_truncated"}`,
and the `parse.done` audit payload gains `backend`. Which parser produced a
given document is always answerable from the audit trail.

## Error handling

- **Per-page isolation.** A page that raises is logged, recorded in `metadata`,
  and skipped; one bad page never fails the document.
- **OCR unavailable.** A missing `ocrmac` / non-macOS host degrades to
  text-only extraction rather than raising.
- **Unsupported suffix.** Raises a clear error that reaches `parse_error`.
- **Whole-document failure.** Still lands in the existing `ParseStatus.FAILED` +
  `parse_error` path that the UI already surfaces.

## Packaging

`pdfplumber`, `pypdfium2`, `ocrmac`, `python-docx` are added to
`pyproject.toml` and **bundled** in the app (~30 MB, against docling's 271 MB).
They must be added to the PyInstaller spec's `hiddenimports`/`collect` and must
**not** appear in `excludes` — bundling them is the entire point. `ocrmac`
additionally needs `pyobjc-framework-Vision`.

`scripts/build_intel_app.sh` keeps its `DENY_RE` for the docling stack; none of
the new dependencies match it.

## Testing

Binary fixtures are gitignored, so tests synthesise their inputs with Pillow and
`python-docx` rather than adding downloads.

- native PDF: text extraction, heading detection, table → markdown;
- native DOCX: heading levels, tables;
- OCR path: image-only PDF produces text; skipped where Vision is unavailable;
- OCR policy: no re-OCR of pages that have a text layer; `ocr_max_pages`
  truncation is recorded;
- backend resolution: docling present, docling absent, explicit override;
- per-page isolation: one raising page does not fail the document;
- integration: `parse_document_task` with the native backend reaches
  `ParseStatus.DONE` and de-identification then runs.

Existing docling tests are untouched.

## Out of scope

- `parsing/vision_fallback.py` — the Phase-4 **LLM**-vision router for
  low-confidence regions. Distinct from Apple Vision OCR for no-text pages, and
  left alone.
- Re-adding an Intel docling pack. Blocked upstream; revisit if `docling-parse`
  ships Intel wheels.
