"""Single entry point for document parsing; picks the backend.

Docling stays preferred wherever it is importable, so Apple Silicon behaviour
with the ML pack installed is unchanged. Everywhere else — every Intel Mac, and
Apple Silicon before the pack is installed — the bundled native parser runs.
"""

from __future__ import annotations

import importlib
import logging
from functools import cache
from pathlib import Path
from typing import cast

from parsing.docling_parser import ParsedDocument, parse_pdf
from parsing.native_parser import parse_native
from parsing.normalize import normalize_document
from settings.models import ParsingSettings
from settings.store import SettingsGroup, get_group

log = logging.getLogger(__name__)


class ParserUnavailableError(RuntimeError):
    """An explicitly configured backend is not installed."""


@cache
def _docling_importable() -> bool:
    """True only when docling can actually be imported and used.

    Deliberately a real import rather than ``find_spec``: a *present but
    broken* docling is a real configuration, not a hypothetical. The Intel
    build venv carries the ``docling`` package directory while omitting
    ``docling-parse`` (which has no x86_64 macOS wheel), so ``find_spec``
    reports success and the first parse then dies on PackageNotFoundError.
    Probing for real means that machine quietly gets the native backend.

    Cached because importing docling costs seconds.
    """
    try:
        importlib.import_module("docling.document_converter")
    except Exception as exc:  # noqa: BLE001 — any failure means "not usable"
        log.info("docling is not usable here (%s); using the native parser", exc)
        return False
    return True


def resolve_backend() -> str:
    """Return ``"docling"`` or ``"native"`` for this machine and configuration."""
    configured = cast(ParsingSettings, get_group(SettingsGroup.PARSING)).backend
    if configured == "docling":
        if not _docling_importable():
            raise ParserUnavailableError(
                "ParsingSettings.backend is pinned to 'docling' but docling is not "
                "installed. Install the docling-parser ML pack (Admin -> Components), "
                "or set the backend to 'auto'."
            )
        return "docling"
    if configured == "native":
        return "native"
    return "docling" if _docling_importable() else "native"


#: Formats whose structure is already explicit in the file. There is nothing
#: for a layout model to infer, so docling would only add seconds of model time
#: to recover headings that are literal `#` characters.
_ALWAYS_NATIVE: frozenset[str] = frozenset({".md", ".markdown"})


def parse_document(path: Path) -> ParsedDocument:
    """Parse a PDF, DOCX or Markdown file with the best available backend."""
    backend = resolve_backend()
    if path.suffix.lower() in _ALWAYS_NATIVE:
        backend = "native"
    log.info("parsing %s with the %s backend", path.name, backend)
    parsed = parse_pdf(path) if backend == "docling" else parse_native(path)
    parsed.metadata["backend"] = backend
    # Both backends damage text, in overlapping but not identical ways, so the
    # repair belongs here rather than in either one: a document must read the
    # same whichever machine parsed it. See `parsing.normalize`.
    parsed = normalize_document(parsed)
    return parsed
