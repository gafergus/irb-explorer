"""The PyInstaller spec and the in-app docs viewer must agree.

This exists because of a real failure. Deleting the three SME documents on
2026-08-15 broke the packaged build — `IRB Explorer.spec` still listed them as
data files, and PyInstaller failed with "Unable to find ... SME_REVIEW.md".
The Python suite was fully green at the time; nothing in it reads the spec.

Both directions matter, and they fail differently:

- A file the viewer serves but the spec does not bundle is the dangerous one.
  It works in `make dev` and silently vanishes from `/docs` in the shipped
  app, because `list_docs` skips entries whose file is absent. No error, no
  test failure, just a missing page for whoever installed the DMG.
- A file the spec bundles but the viewer does not serve is dead weight in the
  bundle. Harmless, but it means someone edited one list and not the other,
  and next time it might be the other direction.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC = REPO_ROOT / "IRB Explorer.spec"

#: Lines like `    ("README.md", "."),` inside the `datas` list.
_ROOT_MD_DATA = re.compile(r'\(\s*"([A-Za-z0-9_.-]+\.md)"\s*,\s*"\."\s*\)')


def _spec_bundled_markdown() -> set[str]:
    return set(_ROOT_MD_DATA.findall(SPEC.read_text()))


def _viewer_markdown() -> set[str]:
    from api.docs import _DOCS

    return {fname for _slug, _title, fname in _DOCS}


def test_the_spec_exists_where_the_build_script_expects_it() -> None:
    assert SPEC.is_file(), f"{SPEC} is missing; the DMG build reads it by name"


def test_every_doc_the_viewer_serves_is_bundled() -> None:
    """The silent-failure direction: absent files are skipped, not reported."""
    missing = _viewer_markdown() - _spec_bundled_markdown()
    assert not missing, (
        f"{sorted(missing)} are served by /api/docs but not bundled by "
        "IRB Explorer.spec — they will be missing from the packaged app with "
        "no error"
    )


def test_every_bundled_doc_is_actually_served() -> None:
    extra = _spec_bundled_markdown() - _viewer_markdown()
    assert not extra, (
        f"{sorted(extra)} are bundled but not served by /api/docs — either "
        "add them to _DOCS or drop them from the spec"
    )


@pytest.mark.parametrize("filename", sorted(_spec_bundled_markdown()))
def test_every_bundled_doc_is_on_disk(filename: str) -> None:
    """PyInstaller hard-fails on a missing data file. This is that check, run
    in seconds instead of at the end of a ten-minute signed build."""
    assert (REPO_ROOT / filename).is_file(), (
        f"IRB Explorer.spec bundles {filename}, which does not exist — the "
        "DMG build will fail with 'Unable to find ...'"
    )


def test_the_removed_sme_documents_are_not_referenced() -> None:
    """Regression guard for the actual break."""
    bundled = _spec_bundled_markdown()
    for gone in ("SME_REVIEW.md", "SME_ROADMAP.md", "SME_ASKS.md"):
        assert gone not in bundled
        assert not (REPO_ROOT / gone).exists()


def test_pyinstaller_is_a_declared_dev_dependency() -> None:
    """`test_spec_collects_dynamic_imports.py` skips itself without PyInstaller.

    That skip is right for a minimal install and wrong for CI: a whole file
    quietly not running looks exactly like a whole file passing, and those
    checks are the only thing standing between us and shipping another .app
    that cannot start.

    This guard lives HERE, in a module that imports nothing from PyInstaller,
    precisely so it still runs when that one skips. Putting it in the same
    file — which is what I did first — would have made it skip too, and
    guarded nothing.
    """
    import tomllib

    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    dev = data["project"]["optional-dependencies"]["dev"]
    assert any(d.lower().startswith("pyinstaller") for d in dev), (
        "pyinstaller is no longer a declared dev dependency, so the .app "
        "packaging checks silently skip and protect nothing"
    )
