"""Which backend reads which format.

Markdown states its own structure, so there is nothing for a layout model to
work out. Sending it to docling would cost seconds of model time to recover
headings that are already literal `#` characters. It goes to the native parser
whatever the configured backend is.

PDF and DOCX keep the existing behaviour: docling when it is installed, native
otherwise.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from parsing import router


@pytest.fixture
def md(tmp_path: Path) -> Path:
    p = tmp_path / "sops.md"
    p.write_text("# Scope\n\nAll staff.\n")
    return p


def test_markdown_never_goes_to_docling(md: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(router, "resolve_backend", lambda: "docling")
    monkeypatch.setattr(
        router, "parse_pdf", lambda p: pytest.fail("docling must not be used for .md")
    )
    doc = router.parse_document(md)
    assert doc.sections[0].heading == "Scope"


def test_markdown_is_labelled_native_in_metadata(md: Path, monkeypatch: pytest.MonkeyPatch):
    """The record of how a document was read must say what actually read it."""
    monkeypatch.setattr(router, "resolve_backend", lambda: "docling")
    assert router.parse_document(md).metadata["backend"] == "native"


def test_pdf_still_follows_the_configured_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    seen: list[str] = []
    monkeypatch.setattr(router, "resolve_backend", lambda: "docling")
    monkeypatch.setattr(
        router, "parse_pdf", lambda p: seen.append("docling") or _empty()
    )
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4")
    router.parse_document(p)
    assert seen == ["docling"]


def _empty():
    from parsing.docling_parser import ParsedDocument

    return ParsedDocument()
