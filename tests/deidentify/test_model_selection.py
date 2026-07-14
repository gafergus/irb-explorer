"""The de-id NLP model must be named explicitly — never auto-downloaded.

Regression guard for the shipped .app: Presidio's default engine names
``en_core_web_lg`` and, when it is missing, tries to download it. That shells out
to pip, which cannot work inside a frozen bundle — de-id hung in ``running``
forever instead of failing. We only ever hand Presidio a model we have already
confirmed is importable.
"""

from __future__ import annotations

import importlib.util

import pytest

from deidentify import presidio_pass


@pytest.fixture(autouse=True)
def _clear_analyzer_cache():
    presidio_pass.get_analyzer.cache_clear()
    yield
    presidio_pass.get_analyzer.cache_clear()


def _only(monkeypatch, *available: str) -> None:
    """Make `find_spec` report only `available` spaCy models as installed."""
    real = importlib.util.find_spec

    def fake(name: str, *args, **kwargs):
        if name.startswith("en_core_web_") and name not in available:
            return None
        return real(name, *args, **kwargs)

    monkeypatch.setattr(presidio_pass.importlib.util, "find_spec", fake)


def test_prefers_lg_when_the_pack_is_installed(monkeypatch):
    _only(monkeypatch, "en_core_web_lg", "en_core_web_sm")
    assert presidio_pass.resolve_spacy_model() == "en_core_web_lg"


def test_falls_back_to_bundled_sm_when_lg_pack_is_absent(monkeypatch):
    """The shipped .app path: no ML packs installed, de-id must still work."""
    _only(monkeypatch, "en_core_web_sm")
    assert presidio_pass.resolve_spacy_model() == "en_core_web_sm"


def test_raises_rather_than_hanging_when_no_model_is_present(monkeypatch):
    _only(monkeypatch)  # nothing available
    with pytest.raises(RuntimeError, match="No spaCy model available"):
        presidio_pass.resolve_spacy_model()


def test_analyzer_never_asks_presidio_to_pick_the_model(monkeypatch):
    """AnalyzerEngine() with no nlp_engine is what triggered the download."""
    _only(monkeypatch, "en_core_web_sm")
    engine = presidio_pass.get_analyzer()
    loaded = engine.nlp_engine.nlp.keys()
    assert "en" in loaded


def test_sm_still_redacts_the_core_identifiers(monkeypatch):
    _only(monkeypatch, "en_core_web_sm")
    result = presidio_pass.deidentify_text(
        "Dr. Jane Smith (MRN 4483920) at Site 042, jane@stanford.edu, 650-555-1212."
    )
    found = {span.entity_type for span in result.spans}
    assert {"PERSON", "MRN", "EMAIL_ADDRESS", "PHONE_NUMBER"} <= found
    assert "Jane Smith" not in result.redacted_text
    assert "jane@stanford.edu" not in result.redacted_text
