"""ML-pack store: install (file + url), integrity, safe-extract, activate."""

from __future__ import annotations

import hashlib
import io
import sys
import tarfile
from pathlib import Path

import pytest

from mlpacks import store
from mlpacks.models import PackSpec
from mlpacks.paths import complete_marker, pack_dir


def _make_archive(dest: Path, *, member: str = "demopack/__init__.py", body: bytes = b"X = 1\n") -> str:
    """Write a .tar.gz containing one member; return its sha256."""
    with tarfile.open(dest, "w:gz") as tar:
        info = tarfile.TarInfo(member)
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    h = hashlib.sha256()
    h.update(dest.read_bytes())
    return h.hexdigest()


def _spec(**kw) -> PackSpec:
    base = dict(id="test-pack", name="Test", kind="parser", version="1.0.0", import_check="demopack")
    base.update(kw)
    return PackSpec(**base)


@pytest.fixture(autouse=True)
def _packs_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MLPACKS_DIR", str(tmp_path / "packs"))
    yield


def test_install_from_file_and_activate(tmp_path):
    arc = tmp_path / "pack.tar.gz"
    digest = _make_archive(arc)
    spec = _spec(sha256=digest)

    store.install_from_file(spec, arc)
    assert store.is_installed(spec)
    assert complete_marker(spec).exists()
    assert (pack_dir(spec) / "demopack" / "__init__.py").exists()

    # Putting the completed pack dir on sys.path makes the pack importable
    # (this is exactly what activate_installed_packs does for catalog packs).
    import importlib

    sys.path.insert(0, str(pack_dir(spec)))
    try:
        mod = importlib.import_module("demopack")
        assert mod.X == 1
    finally:
        sys.path.remove(str(pack_dir(spec)))
        sys.modules.pop("demopack", None)


def test_checksum_mismatch_rejected(tmp_path):
    arc = tmp_path / "pack.tar.gz"
    _make_archive(arc)
    spec = _spec(sha256="0" * 64)
    with pytest.raises(store.PackIntegrityError):
        store.install_from_file(spec, arc)
    assert not store.is_installed(spec)
    # an error is surfaced for the UI
    status, err = store._status(spec)
    assert status == "error" and err


def test_empty_checksum_skips_verification(tmp_path):
    arc = tmp_path / "pack.tar.gz"
    _make_archive(arc)
    spec = _spec(sha256="")  # not pinned → trusted (local-file path)
    store.install_from_file(spec, arc)
    assert store.is_installed(spec)


def test_path_traversal_blocked(tmp_path):
    arc = tmp_path / "evil.tar.gz"
    with tarfile.open(arc, "w:gz") as tar:
        body = b"pwned"
        info = tarfile.TarInfo("../escape.txt")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    spec = _spec(sha256="")
    with pytest.raises(Exception):
        store.install_from_file(spec, arc)
    assert not (tmp_path / "escape.txt").exists()


def test_install_from_url_file_scheme(tmp_path):
    arc = tmp_path / "pack.tar.gz"
    digest = _make_archive(arc)
    spec = _spec(sha256=digest, url=arc.as_uri())  # file:// URL
    store.install_from_url(spec)
    assert store.is_installed(spec)


def test_remove(tmp_path):
    arc = tmp_path / "pack.tar.gz"
    _make_archive(arc)
    spec = _spec(sha256="")
    store.install_from_file(spec, arc)
    assert store.is_installed(spec)
    store.remove(spec)
    assert not store.is_installed(spec)
