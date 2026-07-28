"""Catalog loading + per-platform pack resolution."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from mlpacks import catalog

CATALOG = textwrap.dedent(
    """\
    packs:
      - id: native-pack
        name: Native
        kind: parser
        version: "1.0.0"
        platform: darwin-arm64
        url: "https://example.invalid/native-1.0.0-darwin-arm64.tar.gz"
        sha256: "aa"
        import_check: nativemod
      - id: native-pack
        name: Native
        kind: parser
        version: "1.0.0"
        platform: darwin-x86_64
        url: "https://example.invalid/native-1.0.0-darwin-x86_64.tar.gz"
        sha256: "bb"
        import_check: nativemod
      - id: portable-pack
        name: Portable
        kind: deid_model
        version: "2.0.0"
        platform: any
        import_check: portablemod
    """
)


@pytest.fixture
def catalog_file(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "ml_packs.yaml"
    path.write_text(CATALOG)
    monkeypatch.setattr(catalog, "CATALOG_FILE", path)
    return path


def _on(monkeypatch, token: str) -> None:
    monkeypatch.setattr(catalog, "_platform_token", lambda: token)


def test_listing_hides_other_platforms(catalog_file, monkeypatch):
    _on(monkeypatch, "darwin-arm64")
    listed = [(s.id, s.platform) for s in catalog.load_catalog()]
    assert listed == [("native-pack", "darwin-arm64"), ("portable-pack", "any")]


def test_get_spec_prefers_this_platform(catalog_file, monkeypatch):
    """A pack with native wheels ships one URL + checksum per platform."""
    _on(monkeypatch, "darwin-x86_64")
    spec = catalog.get_spec("native-pack")
    assert spec is not None
    assert spec.platform == "darwin-x86_64"
    assert spec.sha256 == "bb"

    _on(monkeypatch, "darwin-arm64")
    assert catalog.get_spec("native-pack").sha256 == "aa"


def test_get_spec_falls_back_when_no_platform_matches(catalog_file, monkeypatch):
    """Still resolvable on an unbuilt platform, so the API 404s only on typos."""
    _on(monkeypatch, "linux-x86_64")
    spec = catalog.get_spec("native-pack")
    assert spec is not None and spec.platform == "darwin-arm64"


def test_get_spec_unknown_id(catalog_file, monkeypatch):
    _on(monkeypatch, "darwin-arm64")
    assert catalog.get_spec("nope") is None


def test_missing_catalog_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "CATALOG_FILE", tmp_path / "absent.yaml")
    assert catalog.load_catalog() == []


def test_shipped_catalog_validates():
    """The real corpus/ml_packs.yaml parses under PackSpec(extra='forbid')."""
    specs = catalog.load_catalog(include_all_platforms=True)
    assert specs, "shipped catalog should not be empty"
    for spec in specs:
        assert spec.id and spec.version and spec.kind
        # A published pack must be pinned: URL installs require a checksum.
        if spec.url:
            assert spec.sha256, f"{spec.id} has a URL but no pinned sha256"
