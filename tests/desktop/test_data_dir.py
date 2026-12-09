"""Where a person's data actually lives, across the 2026-09 rename.

The rename changed `DATA_DIR_NAME` from "IRB Explorer" to "VIA" while every
comment around it said the opposite -- that the name was *kept* precisely so
existing installs would keep their key material and database. The code won,
silently, and an upgrade would come up looking like a fresh install: no
studies, no settings, no Anthropic key, and no ML packs (so the parser would
quietly fall back to the native backend).

Reverting is not enough either, because fresh installs of the renamed build
have real data under "VIA". Both populations exist and both have to work.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from data_dir import CURRENT_DATA_DIR_NAME, LEGACY_DATA_DIR_NAMES, resolve_data_dir


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A macOS home with nothing in it yet.

    The rename only ever happened on macOS, and `resolve_data_dir` searches
    `~/Library/Application Support` only there. Everywhere else it returns
    `STORAGE_DIR`, which the session fixture points at a temp directory --
    so without pinning the platform these tests pass on a Mac and fail on the
    Linux CI runner for a reason that has nothing to do with the rename.
    """
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("IRB_DATA_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path))
    support = tmp_path / "Library" / "Application Support"
    support.mkdir(parents=True)
    return support


def _install(directory: Path) -> Path:
    """A directory that is unmistakably somebody's install."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "settings.key").write_text("a-fernet-key")
    (directory / "irb_explorer.db").write_text("")
    return directory


def test_a_fresh_machine_uses_the_current_name(home: Path) -> None:
    assert resolve_data_dir() == home / CURRENT_DATA_DIR_NAME


def test_a_pre_rename_install_is_found_where_it_actually_is(home: Path) -> None:
    """The bug. Everything is under the old name and the app must see it."""
    legacy = _install(home / LEGACY_DATA_DIR_NAMES[0])
    assert resolve_data_dir() == legacy


def test_a_post_rename_install_keeps_the_current_name(home: Path) -> None:
    """Anyone who installed after the rename has real data under VIA, so the
    fix must not orphan them to fix the other population."""
    current = _install(home / CURRENT_DATA_DIR_NAME)
    assert resolve_data_dir() == current


def test_the_current_name_wins_when_both_are_real(home: Path) -> None:
    """Someone who ran both builds. The newer install is the live one; the
    legacy directory is left untouched rather than merged, because merging two
    databases is not something this can decide."""
    _install(home / LEGACY_DATA_DIR_NAMES[0])
    current = _install(home / CURRENT_DATA_DIR_NAME)
    assert resolve_data_dir() == current


def test_an_empty_current_directory_does_not_mask_a_real_legacy_one(
    home: Path,
) -> None:
    """The case on the machine this was found on: `VIA/ml-packs/demopack`
    existed and nothing else did, while the database, both keys and five ML
    packs sat under the old name. Mere existence must not count as an install
    -- only the files that make one.
    """
    (home / CURRENT_DATA_DIR_NAME / "ml-packs" / "demopack").mkdir(parents=True)
    legacy = _install(home / LEGACY_DATA_DIR_NAMES[0])
    assert resolve_data_dir() == legacy


def test_either_identity_file_alone_is_enough(home: Path) -> None:
    """A half-finished first run has one and not the other. Either means a
    person has been here."""
    legacy = home / LEGACY_DATA_DIR_NAMES[0]
    legacy.mkdir(parents=True)
    (legacy / "settings.key").write_text("k")
    assert resolve_data_dir() == legacy


def test_an_explicit_override_beats_everything(home: Path, tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """`IRB_DATA_DIR` is how the container, the tests and the desktop app all
    point somewhere specific. Nothing may second-guess it."""
    _install(home / LEGACY_DATA_DIR_NAMES[0])
    elsewhere = tmp_path / "somewhere-else"
    monkeypatch.setenv("IRB_DATA_DIR", str(elsewhere))
    assert resolve_data_dir() == elsewhere


def test_resolving_creates_nothing(home: Path) -> None:
    """Asking where the data lives is a read. `modules.registry` depends on
    this: a discovery that made the directory would leave one behind on every
    machine that never installs anything."""
    resolve_data_dir()
    assert not (home / CURRENT_DATA_DIR_NAME).exists()
    assert not (home / LEGACY_DATA_DIR_NAMES[0]).exists()


def test_other_platforms_use_the_explicit_storage_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The container and the Linux CI runner never had a rename to recover
    from: there the data dir is `STORAGE_DIR`, and nothing is searched for."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("IRB_DATA_DIR", raising=False)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    assert resolve_data_dir() == tmp_path / "storage"
