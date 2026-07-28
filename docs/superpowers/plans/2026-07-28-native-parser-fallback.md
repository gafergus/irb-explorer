# Native Parser Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make PDF and DOCX parsing work on every Mac — including Intel, where the docling ML pack can never exist — by adding a bundled pure-Python parser with Apple Vision OCR.

**Architecture:** A new `parsing/router.py` becomes the single parse entry point and picks a backend: docling when importable (unchanged Apple Silicon behaviour), otherwise a new `parsing/native_parser.py` built on pdfplumber and python-docx. Pages with no text layer are rendered by pypdfium2 and OCR'd through `parsing/ocr.py`, which wraps the macOS Vision framework via `ocrmac` — no tesseract binary and no torch. Backend and OCR policy live in a new `ParsingSettings` group in the existing encrypted settings store.

**Tech Stack:** Python 3.12, Pydantic v2, pdfplumber, pypdfium2, ocrmac (macOS Vision), python-docx, pytest, PyInstaller.

## Global Constraints

- **Python 3.12.** Type hints everywhere. Functions under 100 lines.
- **Layout: flat `src/`.** Modules import as their directory names (`from parsing.router import ...`), never `src.parsing`.
- **Pydantic v2** for every settings and parsed-document model.
- Run tests with `PYTHONPATH=src .venv/bin/python -m pytest`.
- Settings are read and written **only** through `settings/store.py` (`get_group` / `set_group`) — never by touching the `app_settings` table.
- Binary test fixtures are gitignored: tests **synthesise** their PDFs/DOCX inputs at runtime. Never add a committed binary fixture.
- New dependencies must be **bundled** in the app: added to `hiddenimports`, and never to `excludes` in `IRB Explorer.spec`.
- `ParsedDocument`, `Section`, and `Table` already exist in `src/parsing/docling_parser.py` and are **not** modified — the native backend produces the same shapes.
- Vocabulary discipline: *minimal risk*, *greater than minimal risk*, *RNI*. Never *no risk* / *high risk* / *Adverse Event*.

---

### Task 1: Add and bundle the parser dependencies

**Files:**
- Modify: `pyproject.toml` (dependency list)
- Modify: `IRB Explorer.spec` (hiddenimports)
- Test: `tests/test_pyinstaller_spec.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `pdfplumber`, `pypdfium2`, `ocrmac`, `docx` (python-docx) importable in the venv and bundled in the frozen app.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_pyinstaller_spec.py`:

```python
def test_native_parser_packages_are_bundled_not_excluded():
    """The native parser must ship IN the app — it is the Intel-Mac fallback
    for docling, which is itself excluded and delivered as an ML pack."""
    excludes = _literal_list("excludes")
    for pkg in ("pdfplumber", "pypdfium2", "ocrmac", "docx", "pdfminer"):
        assert pkg not in excludes, f"{pkg} must not be excluded from the bundle"


def test_native_parser_packages_are_collected():
    spec_text = Path("IRB Explorer.spec").read_text()
    for pkg in ("pdfplumber", "pypdfium2", "ocrmac", "docx"):
        assert pkg in spec_text, f"{pkg} must be named in the spec's collect list"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/test_pyinstaller_spec.py -v`
Expected: FAIL — `test_native_parser_packages_are_collected` fails, the packages are not in the spec.

- [ ] **Step 3: Add the dependencies**

In `pyproject.toml`, add to the `dependencies` list (keep alphabetical placement consistent with neighbours):

```toml
    "pdfplumber>=0.11,<1",
    "pypdfium2>=4,<6",
    "ocrmac>=1.0,<2; sys_platform == 'darwin'",
    "python-docx>=1.1,<2",
```

`ocrmac` is marked `darwin`-only: it wraps the macOS Vision framework and has no meaning on the Linux container image.

- [ ] **Step 4: Add them to the frozen bundle**

In `IRB Explorer.spec`, find the existing list of packages passed to `collect_submodules` (the loop that appends to `hiddenimports` around the `spacy` / `en_core_web_sm` block) and add the four packages:

```python
    "pdfplumber", "pdfminer", "pypdfium2", "ocrmac", "docx",
```

Do **not** touch the `excludes` list — docling/torch stay excluded.

- [ ] **Step 5: Install and verify imports**

Run:
```bash
.venv/bin/pip install -e .
PYTHONPATH=src .venv/bin/python -c "import pdfplumber, pypdfium2, ocrmac, docx; print('ok')"
```
Expected: `ok`

- [ ] **Step 6: Confirm the Intel app build still resolves these**

`scripts/build_intel_app.sh` refuses packages with no x86_64 artifact via
`DENY_RE='^(torch|torchvision|docling-parse)=='`. Verify none of the new
dependencies match it and that each has an Intel wheel:

```bash
grep -n "DENY_RE" scripts/build_intel_app.sh
for p in pdfplumber pypdfium2 ocrmac python-docx reportlab; do
  printf "%-14s " "$p"
  .venv/bin/pip download --no-deps --only-binary=:all: \
    --platform macosx_11_0_x86_64 --python-version 3.12 "$p" -d /tmp/wheelcheck \
    2>&1 | grep -oE "Saved .*|No matching distribution.*" | head -1
done
```
Expected: `DENY_RE` unchanged and matching none of them; every package reports `Saved …`. If any reports "No matching distribution", stop — that package cannot ship to Intel and the plan needs revisiting.

- [ ] **Step 7: Run the tests**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/test_pyinstaller_spec.py -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml "IRB Explorer.spec" tests/test_pyinstaller_spec.py
git commit -m "build(parsing): bundle pdfplumber/pypdfium2/ocrmac/python-docx"
```

---

### Task 2: ParsingSettings group

**Files:**
- Modify: `src/settings/models.py`
- Modify: `src/settings/store.py`
- Test: `tests/settings/test_parsing_settings.py` (create)

**Interfaces:**
- Consumes: `SettingsGroup`, `get_group`, `set_group` from `settings.store`.
- Produces: `settings.models.ParsingSettings` with fields `backend: str` (`"auto"|"docling"|"native"`, default `"auto"`), `ocr_enabled: bool = True`, `ocr_max_pages: int = 50`; and `SettingsGroup.PARSING`.

- [ ] **Step 1: Write the failing test**

Create `tests/settings/test_parsing_settings.py`:

```python
"""ParsingSettings — parser backend choice and OCR policy."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from settings.models import ParsingSettings
from settings.store import SettingsGroup, get_group, set_group


def test_defaults_prefer_docling_with_ocr_on():
    s = ParsingSettings()
    assert s.backend == "auto"
    assert s.ocr_enabled is True
    assert s.ocr_max_pages == 50


@pytest.mark.parametrize("backend", ["auto", "docling", "native"])
def test_valid_backends_accepted(backend):
    assert ParsingSettings(backend=backend).backend == backend


def test_unknown_backend_rejected():
    with pytest.raises(ValidationError):
        ParsingSettings(backend="tesseract")


def test_ocr_max_pages_must_be_positive():
    with pytest.raises(ValidationError):
        ParsingSettings(ocr_max_pages=0)


def test_round_trips_through_the_encrypted_store():
    set_group(SettingsGroup.PARSING, ParsingSettings(backend="native", ocr_max_pages=5))
    loaded = get_group(SettingsGroup.PARSING)
    assert loaded.backend == "native"
    assert loaded.ocr_max_pages == 5


def test_group_defaults_when_no_row_exists():
    assert get_group(SettingsGroup.PARSING).backend == "auto"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/settings/test_parsing_settings.py -v`
Expected: FAIL with `ImportError: cannot import name 'ParsingSettings'`

- [ ] **Step 3: Add the model**

In `src/settings/models.py`, following the style of `EnvironmentSettings`:

```python
class ParsingSettings(BaseModel):
    """Parser backend selection and OCR policy.

    ``backend="auto"`` prefers docling wherever it is importable (the ML pack)
    and falls back to the bundled pure-Python parser otherwise — which is the
    only option on Intel Macs, where the docling pack cannot exist.
    """

    backend: Literal["auto", "docling", "native"] = "auto"
    ocr_enabled: bool = True
    # OCR costs roughly 1-3s/page; without a cap a long scanned protocol would
    # occupy a background task for many minutes.
    ocr_max_pages: int = Field(default=50, gt=0)
```

Ensure `Literal` and `Field` are imported at the top of the file (`from typing import Literal`, `from pydantic import BaseModel, Field`).

- [ ] **Step 4: Register the group**

In `src/settings/store.py`, add `PARSING = "parsing"` to the `SettingsGroup` enum, import `ParsingSettings`, and add `SettingsGroup.PARSING: ParsingSettings` to `_GROUP_MODELS`.

- [ ] **Step 5: Run the tests**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/settings/ -v`
Expected: PASS (including the pre-existing settings tests)

- [ ] **Step 6: Commit**

```bash
git add src/settings/models.py src/settings/store.py tests/settings/test_parsing_settings.py
git commit -m "feat(settings): add ParsingSettings group for backend + OCR policy"
```

---

### Task 3: Apple Vision OCR module

**Files:**
- Create: `src/parsing/ocr.py`
- Test: `tests/parsing/test_ocr.py` (create)

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `parsing.ocr.ocr_available() -> bool`
  - `parsing.ocr.ocr_pdf_pages(path: Path, page_numbers: Sequence[int], *, dpi: int = 200) -> dict[int, str]` — maps 0-based page index to recognised text; returns `{}` when OCR is unavailable.

- [ ] **Step 1: Write the failing test**

Create `tests/parsing/test_ocr.py`:

```python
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
    pdf = _scanned_pdf(tmp_path / "scan.pdf", ["Page one text"])
    if not ocr.ocr_available():
        pytest.skip("Apple Vision OCR unavailable on this host")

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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/test_ocr.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'parsing.ocr'`

- [ ] **Step 3: Write the implementation**

Create `src/parsing/ocr.py`:

```python
"""OCR for PDF pages that carry no text layer, via the macOS Vision framework.

Deliberately NOT tesseract and NOT torch: `ocrmac` wraps Apple's on-device
Vision API, so this adds no external binary and no ML stack — the two things
that make the docling pack unshippable on Intel Macs.

This is distinct from `parsing/vision_fallback.py`, which is the Phase-4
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
```

- [ ] **Step 4: Run the tests**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/test_ocr.py -v`
Expected: PASS (OCR tests skip on non-macOS hosts)

- [ ] **Step 5: Commit**

```bash
git add src/parsing/ocr.py tests/parsing/test_ocr.py
git commit -m "feat(parsing): Apple Vision OCR for pages with no text layer"
```

---

### Task 4: Native PDF parser — text, headings, tables

**Files:**
- Create: `src/parsing/native_parser.py`
- Test: `tests/parsing/test_native_parser_pdf.py` (create)

**Interfaces:**
- Consumes: `ParsedDocument`, `Section`, `Table` from `parsing.docling_parser`.
- Produces: `parsing.native_parser.parse_native(path: Path) -> ParsedDocument`, plus `_looks_like_heading(line: str) -> bool` and `_table_to_markdown(rows: list[list[str | None]]) -> str` used by its tests.

Note: OCR is wired in during Task 6. This task is text, headings and tables only.

- [ ] **Step 1: Write the failing test**

Create `tests/parsing/test_native_parser_pdf.py`:

```python
"""Native (no-docling) PDF parsing: text, heading detection, tables."""

from __future__ import annotations

from pathlib import Path

import pytest

from parsing.native_parser import _looks_like_heading, _table_to_markdown, parse_native

reportlab = pytest.importorskip("reportlab", reason="synthesised PDFs need reportlab")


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
```

`reportlab` is **not** currently installed (verified 2026-07-28). Add it to the dev/test extra in `pyproject.toml` in this step and reinstall — synthesising a PDF with a real text layer requires a writer, and `reportlab` is pure Python with a macOS x86_64-safe wheel:

```toml
    "reportlab>=4,<5",
```

Then: `.venv/bin/pip install -e ".[dev]"` (use whichever extra name `pyproject.toml` already defines for test-only deps).

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/test_native_parser_pdf.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'parsing.native_parser'`

- [ ] **Step 3: Write the implementation**

Create `src/parsing/native_parser.py`:

```python
"""Pure-Python parsing for PDF and DOCX — the backend that ships in the app.

Docling is excluded from both frozen bundles and delivered as an optional ML
pack, and that pack cannot exist for Intel Macs (docling-parse publishes no
x86_64 macOS wheel). This module is what makes ingest work there, and on Apple
Silicon before the pack is installed. It produces the same ParsedDocument shape
as the docling backend so nothing downstream can tell the difference.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from parsing.docling_parser import ParsedDocument, Section, Table

log = logging.getLogger(__name__)

# A heading is short, and either numbered ("5.2 Risks") or Title/UPPER case.
_NUMBERED = re.compile(r"^\d+(\.\d+)*\.?\s+\S")
_MAX_HEADING_CHARS = 80


def _looks_like_heading(line: str) -> bool:
    text = line.strip()
    if not text or len(text) > _MAX_HEADING_CHARS or text.endswith("."):
        return False
    if _NUMBERED.match(text):
        return True
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def _heading_level(line: str) -> int:
    match = _NUMBERED.match(line.strip())
    if not match:
        return 1
    return line.strip().split()[0].rstrip(".").count(".") + 1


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


def _parse_pdf(path: Path) -> ParsedDocument:
    import pdfplumber

    lines: list[tuple[str, int]] = []
    tables: list[Table] = []
    page_failures: list[int] = []

    with pdfplumber.open(str(path)) as pdf:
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

    sections = _sections_from_lines(lines)
    return ParsedDocument(
        sections=sections,
        tables=tables,
        full_text_markdown=_render_markdown(sections, tables),
        metadata={"backend": "native", "page_failures": page_failures},
    )


def _render_markdown(sections: list[Section], tables: list[Table]) -> str:
    parts: list[str] = []
    for section in sections:
        if section.heading:
            parts.append(f"{'#' * min(section.level, 6)} {section.heading}")
        if section.text:
            parts.append(section.text)
    parts += [t.markdown for t in tables if t.markdown]
    return "\n\n".join(parts).strip()


def parse_native(path: Path) -> ParsedDocument:
    """Parse a PDF or DOCX without docling."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf(path)
    raise ValueError(f"native parser cannot handle '{suffix}' files: {path.name}")
```

- [ ] **Step 4: Run the tests**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/test_native_parser_pdf.py -v`
Expected: PASS

- [ ] **Step 5: Verify against a real protocol**

Run:
```bash
PYTHONPATH=src .venv/bin/python -c "
from pathlib import Path
from parsing.native_parser import parse_native
p = parse_native(Path('tests/fixtures/protocols/NCT04650555_BIO300.pdf'))
print('chars', len(p.full_text_markdown), 'sections', len(p.sections), 'tables', len(p.tables))
"
```
Expected: on the order of 125,000 characters and roughly 18 tables. If the fixture is absent, run `make fixtures` first. This is a sanity check, not an assertion — real-document output varies.

- [ ] **Step 6: Commit**

```bash
git add src/parsing/native_parser.py tests/parsing/test_native_parser_pdf.py pyproject.toml
git commit -m "feat(parsing): native PDF parser with heading and table extraction"
```

---

### Task 5: Native DOCX parsing

**Files:**
- Modify: `src/parsing/native_parser.py`
- Test: `tests/parsing/test_native_parser_docx.py` (create)

**Interfaces:**
- Consumes: `parse_native` from Task 4.
- Produces: `parse_native` additionally accepting `.docx`.

DOCX matters as much as PDF here: HRP-503 protocol templates and the partner's OneAegis application export are both `.docx`, and docling was handling them.

- [ ] **Step 1: Write the failing test**

Create `tests/parsing/test_native_parser_docx.py`:

```python
"""Native (no-docling) DOCX parsing."""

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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/test_native_parser_docx.py -v`
Expected: FAIL with `ValueError: native parser cannot handle '.docx' files`

- [ ] **Step 3: Write the implementation**

Add to `src/parsing/native_parser.py`:

```python
def _docx_heading_level(style_name: str) -> int | None:
    """'Heading 2' → 2; anything else → None (i.e. body text)."""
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
        metadata={"backend": "native", "page_failures": []},
    )
```

Then extend the dispatcher in `parse_native`:

```python
    if suffix == ".docx":
        return _parse_docx(path)
```

- [ ] **Step 4: Run the tests**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/parsing/native_parser.py tests/parsing/test_native_parser_docx.py
git commit -m "feat(parsing): native DOCX parsing with heading levels and tables"
```

---

### Task 6: Wire OCR into the native PDF path

**Files:**
- Modify: `src/parsing/native_parser.py`
- Test: `tests/parsing/test_native_parser_ocr.py` (create)

**Interfaces:**
- Consumes: `ocr.ocr_pdf_pages`, `ocr.ocr_available` (Task 3); `ParsingSettings`, `SettingsGroup`, `get_group` (Task 2).
- Produces: `parse_native` filling `metadata["ocr_pages"]` (list of 1-based page numbers OCR'd) and `metadata["ocr_truncated"]` (bool).

- [ ] **Step 1: Write the failing test**

Create `tests/parsing/test_native_parser_ocr.py`:

```python
"""OCR policy inside the native PDF parser."""

from __future__ import annotations

from pathlib import Path

import pytest

from parsing import native_parser
from settings.models import ParsingSettings
from settings.store import SettingsGroup, set_group


def _scanned_pdf(path: Path, pages: int = 1) -> Path:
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


def test_pages_without_a_text_layer_are_ocred(tmp_path, monkeypatch):
    monkeypatch.setattr(native_parser.ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(
        native_parser.ocr, "ocr_pdf_pages", lambda p, pages, **kw: {i: "RECOVERED" for i in pages}
    )
    parsed = native_parser.parse_native(_scanned_pdf(tmp_path / "scan.pdf"))
    assert "RECOVERED" in parsed.full_text_markdown
    assert parsed.metadata["ocr_pages"] == [1]


def test_pages_with_text_are_never_reocred(tmp_path, monkeypatch):
    reportlab = pytest.importorskip("reportlab")
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    pdf = tmp_path / "text.pdf"
    c = canvas.Canvas(str(pdf), pagesize=letter)
    c.drawString(72, 720, "1. Background")
    c.save()

    called = {"n": 0}

    def spy(path, pages, **kw):
        called["n"] += 1
        return {}

    monkeypatch.setattr(native_parser.ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(native_parser.ocr, "ocr_pdf_pages", spy)
    parsed = native_parser.parse_native(pdf)
    assert parsed.metadata["ocr_pages"] == []
    assert called["n"] == 0


def test_ocr_can_be_disabled(tmp_path, monkeypatch):
    set_group(SettingsGroup.PARSING, ParsingSettings(ocr_enabled=False))
    monkeypatch.setattr(native_parser.ocr, "ocr_available", lambda: True)
    monkeypatch.setattr(
        native_parser.ocr, "ocr_pdf_pages", lambda p, pages, **kw: {i: "SHOULD NOT APPEAR" for i in pages}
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/test_native_parser_ocr.py -v`
Expected: FAIL — `AttributeError: module 'parsing.native_parser' has no attribute 'ocr'`

- [ ] **Step 3: Write the implementation**

In `src/parsing/native_parser.py`, add the import:

```python
from parsing import ocr
```

Replace the body of `_parse_pdf` so that it records which pages produced no text, then OCRs them. Keep the per-page `try/except` exactly as it is; add after the `with pdfplumber.open(...)` block:

```python
    empty_pages = _pages_without_text(lines, page_count)
    ocr_pages, truncated = _run_ocr(path, empty_pages)
    for page_no, text in sorted(ocr_pages.items()):
        for raw in text.splitlines():
            if raw.strip():
                lines.append((raw, page_no))
    lines.sort(key=lambda pair: pair[1])
```

and add the two helpers:

```python
def _pages_without_text(lines: list[tuple[str, int]], page_count: int) -> list[int]:
    """1-based pages that yielded no text layer — i.e. scans."""
    seen = {page for _text, page in lines}
    return [p for p in range(1, page_count + 1) if p not in seen]


def _run_ocr(path: Path, pages: list[int]) -> tuple[dict[int, str], bool]:
    """OCR the given 1-based pages under the configured policy.

    Returns (page → text, truncated). Never raises: OCR is an enhancement, and
    a document must still parse when it is unavailable or disabled.
    """
    if not pages:
        return {}, False
    settings = get_group(SettingsGroup.PARSING)
    if not settings.ocr_enabled or not ocr.ocr_available():
        return {}, False

    truncated = len(pages) > settings.ocr_max_pages
    selected = pages[: settings.ocr_max_pages]
    if truncated:
        log.warning(
            "OCR capped at %s of %s pages for %s (ParsingSettings.ocr_max_pages)",
            settings.ocr_max_pages, len(pages), path.name,
        )
    # ocr_pdf_pages takes 0-based indices; our page numbers are 1-based.
    recognised = ocr.ocr_pdf_pages(path, [p - 1 for p in selected])
    return {index + 1: text for index, text in recognised.items()}, truncated
```

`_parse_pdf` must capture `page_count = len(pdf.pages)` inside the `with` block, and its `metadata` becomes:

```python
        metadata={
            "backend": "native",
            "page_failures": page_failures,
            "ocr_pages": sorted(ocr_pages),
            "ocr_truncated": truncated,
        },
```

Add the settings imports at the top:

```python
from settings.store import SettingsGroup, get_group
```

Also add `"ocr_pages": [], "ocr_truncated": False` to `_parse_docx`'s metadata so both backends carry the same keys.

- [ ] **Step 4: Run the tests**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/parsing/native_parser.py tests/parsing/test_native_parser_ocr.py
git commit -m "feat(parsing): OCR pages with no text layer, under a configurable cap"
```

---

### Task 7: Backend router

**Files:**
- Create: `src/parsing/router.py`
- Test: `tests/parsing/test_router.py` (create)

**Interfaces:**
- Consumes: `parse_native` (Tasks 4–6), `docling_parser.parse_pdf`, `ParsingSettings` (Task 2).
- Produces:
  - `parsing.router.resolve_backend() -> str` returning `"docling"` or `"native"`
  - `parsing.router.parse_document(path: Path) -> ParsedDocument`

- [ ] **Step 1: Write the failing test**

Create `tests/parsing/test_router.py`:

```python
"""Backend selection: docling when present, native otherwise."""

from __future__ import annotations

from pathlib import Path

import pytest

from parsing import router
from parsing.docling_parser import ParsedDocument
from settings.models import ParsingSettings
from settings.store import SettingsGroup, set_group


def test_auto_prefers_docling_when_importable(monkeypatch):
    monkeypatch.setattr(router, "_docling_importable", lambda: True)
    assert router.resolve_backend() == "docling"


def test_auto_falls_back_to_native_without_docling(monkeypatch):
    """The Intel-Mac case: the docling pack cannot exist there."""
    monkeypatch.setattr(router, "_docling_importable", lambda: False)
    assert router.resolve_backend() == "native"


def test_explicit_native_wins_over_available_docling(monkeypatch):
    monkeypatch.setattr(router, "_docling_importable", lambda: True)
    set_group(SettingsGroup.PARSING, ParsingSettings(backend="native"))
    assert router.resolve_backend() == "native"


def test_forcing_a_missing_docling_is_an_error_not_a_downgrade(monkeypatch):
    """An operator who pinned a backend must learn it is absent."""
    monkeypatch.setattr(router, "_docling_importable", lambda: False)
    set_group(SettingsGroup.PARSING, ParsingSettings(backend="docling"))
    with pytest.raises(router.ParserUnavailableError, match="docling"):
        router.resolve_backend()


def test_parse_document_delegates_to_the_chosen_backend(monkeypatch, tmp_path):
    called = {}

    def fake_native(path):
        called["native"] = path
        return ParsedDocument(full_text_markdown="native output")

    monkeypatch.setattr(router, "_docling_importable", lambda: False)
    monkeypatch.setattr(router, "parse_native", fake_native)
    doc = tmp_path / "p.pdf"
    doc.write_bytes(b"%PDF-1.4\n")

    parsed = router.parse_document(doc)
    assert parsed.full_text_markdown == "native output"
    assert called["native"] == doc


def test_parse_document_uses_docling_when_selected(monkeypatch, tmp_path):
    monkeypatch.setattr(router, "_docling_importable", lambda: True)
    monkeypatch.setattr(
        router, "parse_pdf", lambda path: ParsedDocument(full_text_markdown="docling output")
    )
    doc = tmp_path / "p.pdf"
    doc.write_bytes(b"%PDF-1.4\n")
    assert router.parse_document(doc).full_text_markdown == "docling output"


def test_docling_result_is_stamped_with_its_backend(monkeypatch, tmp_path):
    monkeypatch.setattr(router, "_docling_importable", lambda: True)
    monkeypatch.setattr(router, "parse_pdf", lambda path: ParsedDocument())
    doc = tmp_path / "p.pdf"
    doc.write_bytes(b"%PDF-1.4\n")
    assert router.parse_document(doc).metadata["backend"] == "docling"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/test_router.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'parsing.router'`

- [ ] **Step 3: Write the implementation**

Create `src/parsing/router.py`:

```python
"""Single entry point for document parsing; picks the backend.

Docling stays preferred wherever it is importable, so Apple Silicon behaviour
with the ML pack installed is unchanged. Everywhere else — every Intel Mac, and
Apple Silicon before the pack is installed — the bundled native parser runs.
"""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

from parsing.docling_parser import ParsedDocument, parse_pdf
from parsing.native_parser import parse_native
from settings.store import SettingsGroup, get_group

log = logging.getLogger(__name__)


class ParserUnavailableError(RuntimeError):
    """An explicitly configured backend is not installed."""


def _docling_importable() -> bool:
    try:
        return importlib.util.find_spec("docling") is not None
    except (ImportError, ValueError):
        return False


def resolve_backend() -> str:
    """Return ``"docling"`` or ``"native"`` for this machine and configuration."""
    configured = get_group(SettingsGroup.PARSING).backend
    if configured == "docling":
        if not _docling_importable():
            raise ParserUnavailableError(
                "ParsingSettings.backend is pinned to 'docling' but docling is not "
                "installed. Install the docling-parser ML pack (Admin → Components), "
                "or set the backend to 'auto'."
            )
        return "docling"
    if configured == "native":
        return "native"
    return "docling" if _docling_importable() else "native"


def parse_document(path: Path) -> ParsedDocument:
    """Parse a PDF or DOCX with the best available backend."""
    backend = resolve_backend()
    log.info("parsing %s with the %s backend", path.name, backend)
    parsed = parse_pdf(path) if backend == "docling" else parse_native(path)
    parsed.metadata["backend"] = backend
    return parsed
```

- [ ] **Step 4: Run the tests**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/parsing/router.py tests/parsing/test_router.py
git commit -m "feat(parsing): backend router preferring docling with native fallback"
```

---

### Task 8: Wire the router into the pipeline

**Files:**
- Modify: `src/pipeline.py:31` (import) and the `parse.done` audit payload
- Test: `tests/parsing/test_pipeline_backend.py` (create)

**Interfaces:**
- Consumes: `router.parse_document` (Task 7).
- Produces: `pipeline.parse_document_task` parsing through the router; `parse.done` audit payload carrying `backend`.

- [ ] **Step 1: Write the failing test**

Create `tests/parsing/test_pipeline_backend.py`:

```python
"""parse_document_task routes through the backend router."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from db.models import AuditEvent, Document, ParseStatus
from db.session import SessionLocal
from parsing.docling_parser import ParsedDocument


def _audit(session, event_type: str) -> AuditEvent | None:
    return session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == event_type)
    ).first()


def test_parse_uses_the_router_and_records_the_backend(monkeypatch, seeded_document_id):
    import pipeline

    monkeypatch.setattr(
        pipeline,
        "parse_document",
        lambda path: ParsedDocument(full_text_markdown="text", metadata={"backend": "native"}),
    )
    pipeline.parse_document_task(seeded_document_id)

    with SessionLocal() as session:
        document = session.get(Document, seeded_document_id)
        assert document.parse_status == ParseStatus.DONE
        event = _audit(session, "parse.done")
        assert event is not None
        assert event.payload["backend"] == "native"


def test_parse_failure_still_surfaces_to_the_ui(monkeypatch, seeded_document_id):
    import pipeline

    def boom(path):
        raise RuntimeError("no parser available")

    monkeypatch.setattr(pipeline, "parse_document", boom)
    pipeline.parse_document_task(seeded_document_id)

    with SessionLocal() as session:
        document = session.get(Document, seeded_document_id)
        assert document.parse_status == ParseStatus.FAILED
        assert "no parser available" in document.parse_error
```

Add this fixture at the top of the same file. It follows the seeding pattern in `tests/deidentify/test_audit_logging.py` — `Submission.study_id` is NOT NULL, so a `Study` must exist first:

```python
@pytest.fixture()
def seeded_document_id(tmp_path) -> str:
    from db.models import DocumentKind, ParseStatus, Study, Submission

    source = tmp_path / "protocol.pdf"
    source.write_bytes(b"%PDF-1.4\n%stub - the parser is monkeypatched in these tests\n")

    with SessionLocal() as session:
        study = Study(title="Test Study", pi_name="Test PI")
        session.add(study)
        session.flush()
        submission = Submission(study_id=study.id, status="received")
        session.add(submission)
        session.flush()
        document = Document(
            submission_id=submission.id,
            kind=DocumentKind.PROTOCOL,
            filename="protocol.pdf",
            original_path=str(source),
            parse_status=ParseStatus.PENDING,
        )
        session.add(document)
        session.commit()
        return document.id
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/python -m pytest tests/parsing/test_pipeline_backend.py -v`
Expected: FAIL — `pipeline` has no attribute `parse_document`.

- [ ] **Step 3: Change the import**

In `src/pipeline.py`, replace

```python
from parsing.docling_parser import ParsedDocument, parse_pdf
```

with

```python
from parsing.docling_parser import ParsedDocument
from parsing.router import parse_document
```

and change the call site (currently `parsed = parse_pdf(local_pdf)`) to:

```python
                parsed = parse_document(local_pdf)
```

- [ ] **Step 4: Record the backend in the audit trail**

In the `parse.done` `record_event` payload, add:

```python
                    "backend": parsed.metadata.get("backend", "unknown"),
```

- [ ] **Step 5: Run the full suite**

Run: `PYTHONPATH=src .venv/bin/python -m pytest -q`
Expected: PASS — no regressions. The pre-existing count was 752 tests before this plan.

- [ ] **Step 6: Verify a real end-to-end parse with the native backend**

Run:
This dev machine has docling installed, so the native path must be forced through the settings store — there is no env-var override by design:

```bash
PYTHONPATH=src .venv/bin/python -c "
from pathlib import Path
from settings.models import ParsingSettings
from settings.store import SettingsGroup, set_group, get_group
from parsing.router import parse_document, resolve_backend

original = get_group(SettingsGroup.PARSING)
set_group(SettingsGroup.PARSING, ParsingSettings(backend='native'))
try:
    print('backend:', resolve_backend())
    p = parse_document(Path('tests/fixtures/protocols/NCT04650555_BIO300.pdf'))
    print('chars', len(p.full_text_markdown), 'tables', len(p.tables), 'via', p.metadata['backend'])
finally:
    set_group(SettingsGroup.PARSING, original)
"
```
Expected: `backend: native`, then roughly 125,000 characters and about 18 tables. Run `make fixtures` first if the fixture is absent. Restoring the original setting matters — this writes to the dev DB, not a test DB.

- [ ] **Step 7: Commit**

```bash
git add src/pipeline.py tests/parsing/test_pipeline_backend.py
git commit -m "feat(parsing): route ingest through the backend router"
```

---

## Verification

After all tasks:

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q          # full suite, no regressions
.venv/bin/python -m ruff check src tests              # no new lint (baseline: 32 errors)
cd frontend && npm run typecheck                      # unchanged, should stay clean
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
```

Then rebuild the apps so the fix actually ships — none of this reaches an SME until the `.dmg`s are rebuilt:

```bash
bash scripts/build_release_dmgs.sh
```

Install the Intel `.dmg` on an Intel Mac, upload a PDF, and confirm it reaches `PARSED` rather than `FAILED`. That is the acceptance test this whole plan exists for.
