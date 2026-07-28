"""Backend selection: docling when present, native otherwise."""

from __future__ import annotations

import pytest

from parsing import router
from parsing.docling_parser import ParsedDocument
from settings.models import ParsingSettings
from settings.store import SettingsGroup, set_group


def test_auto_prefers_docling_when_importable(monkeypatch):
    monkeypatch.setattr(router, "_docling_importable", lambda: True)
    assert router.resolve_backend() == "docling"


def test_half_installed_docling_counts_as_unavailable(monkeypatch):
    """A present-but-broken docling must not be selected.

    Observed for real on the Intel build venv: the `docling` package directory
    is there, but `docling-parse` is not installed (it has no x86_64 macOS
    wheel), so importing docling raises PackageNotFoundError. Probing with
    find_spec alone sees the directory, picks docling, and every parse dies —
    exactly the failure this whole fallback exists to prevent.
    """

    def explode(name):
        raise ModuleNotFoundError("No package metadata was found for docling-parse")

    monkeypatch.setattr(router.importlib, "import_module", explode)
    router._docling_importable.cache_clear()
    try:
        assert router._docling_importable() is False
        assert router.resolve_backend() == "native"
    finally:
        router._docling_importable.cache_clear()


def test_docling_probe_is_cached(monkeypatch):
    """Importing docling is slow; probe it once per process."""
    calls = {"n": 0}

    def counting(name):
        calls["n"] += 1
        return object()

    monkeypatch.setattr(router.importlib, "import_module", counting)
    router._docling_importable.cache_clear()
    try:
        router._docling_importable()
        router._docling_importable()
        assert calls["n"] == 1
    finally:
        router._docling_importable.cache_clear()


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
