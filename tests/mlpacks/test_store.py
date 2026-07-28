"""ML-pack store: install (file + url), integrity, safe-extract, activate."""

from __future__ import annotations

import hashlib
import io
import shutil
import sys
import tarfile
import zipfile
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
    # PackError (not a raw tarfile error) so the upload endpoint answers 422.
    with pytest.raises(store.PackError):
        store.install_from_file(spec, arc)
    assert not (tmp_path / "escape.txt").exists()


def test_install_from_url_file_scheme(tmp_path):
    arc = tmp_path / "pack.tar.gz"
    digest = _make_archive(arc)
    spec = _spec(sha256=digest, url=arc.as_uri())  # file:// URL
    store.install_from_url(spec)
    assert store.is_installed(spec)


# --- archive formats -------------------------------------------------------
#
# An admin building a pack by hand reaches for whatever archiver is closest:
# `tar -czf` (.tar.gz), `tar -cf` (.tar), or Finder's right-click → Compress
# (.zip). All three must install.


def test_install_from_plain_uncompressed_tar(tmp_path):
    arc = tmp_path / "pack.tar"
    with tarfile.open(arc, "w") as tar:
        body = b"X = 1\n"
        info = tarfile.TarInfo("demopack/__init__.py")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    spec = _spec(sha256="")
    store.install_from_file(spec, arc)
    assert store.is_installed(spec)
    assert (pack_dir(spec) / "demopack" / "__init__.py").exists()


def test_install_from_zip(tmp_path):
    arc = tmp_path / "pack.zip"
    with zipfile.ZipFile(arc, "w") as zf:
        zf.writestr("demopack/__init__.py", "X = 1\n")
    spec = _spec(sha256="")
    store.install_from_file(spec, arc)
    assert store.is_installed(spec)
    assert (pack_dir(spec) / "demopack" / "__init__.py").exists()


def test_zip_preserves_executable_bit(tmp_path):
    arc = tmp_path / "pack.zip"
    with zipfile.ZipFile(arc, "w") as zf:
        zf.writestr("demopack/__init__.py", "X = 1\n")
        info = zipfile.ZipInfo("demopack/bin/tool")
        info.external_attr = (0o755 & 0xFFFF) << 16
        zf.writestr(info, "#!/bin/sh\n")
    spec = _spec(sha256="")
    store.install_from_file(spec, arc)
    tool = pack_dir(spec) / "demopack" / "bin" / "tool"
    assert tool.stat().st_mode & 0o111, "executable bit lost — native pack tools would not run"


def test_non_archive_rejected_with_actionable_message(tmp_path):
    arc = tmp_path / "notanarchive.bin"
    arc.write_bytes(b"definitely not an archive")
    spec = _spec(sha256="")
    with pytest.raises(store.PackError) as exc:
        store.install_from_file(spec, arc)
    assert ".tar.gz" in str(exc.value) and ".zip" in str(exc.value)
    assert not store.is_installed(spec)


# --- zip safe-extract ------------------------------------------------------
#
# zipfile has no equivalent of tarfile's `filter="data"`, so the traversal /
# absolute-path / symlink guards are ours to enforce.


@pytest.mark.parametrize("member", ["../escape.txt", "/tmp/escape.txt", "a/../../escape.txt"])
def test_zip_path_traversal_blocked(tmp_path, member):
    arc = tmp_path / "evil.zip"
    with zipfile.ZipFile(arc, "w") as zf:
        zf.writestr(member, "pwned")
    spec = _spec(sha256="")
    with pytest.raises(store.PackError):
        store.install_from_file(spec, arc)
    assert not store.is_installed(spec)
    assert not (tmp_path / "escape.txt").exists()


def test_zip_symlink_blocked(tmp_path):
    arc = tmp_path / "evil.zip"
    with zipfile.ZipFile(arc, "w") as zf:
        info = zipfile.ZipInfo("demopack/link")
        info.external_attr = (0o120777 & 0xFFFF) << 16  # S_IFLNK
        zf.writestr(info, "/etc/passwd")
    spec = _spec(sha256="")
    with pytest.raises(store.PackError):
        store.install_from_file(spec, arc)
    assert not store.is_installed(spec)


# --- layout normalisation + verification -----------------------------------


def test_single_wrapper_directory_is_flattened(tmp_path):
    """`tar -czf pack.tar.gz my-build/` nests everything one level too deep.

    sys.path gets the pack dir itself, so an un-flattened wrapper would make
    the pack import-invisible even though the install "succeeded".
    """
    arc = tmp_path / "pack.tar.gz"
    with tarfile.open(arc, "w:gz") as tar:
        body = b"X = 1\n"
        info = tarfile.TarInfo("my-build/demopack/__init__.py")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    spec = _spec(sha256="")
    store.install_from_file(spec, arc)
    assert (pack_dir(spec) / "demopack" / "__init__.py").exists()
    assert not (pack_dir(spec) / "my-build").exists()


def test_correct_layout_is_not_flattened(tmp_path):
    """A pack whose import_check already resolves at the root is left alone."""
    arc = tmp_path / "pack.tar.gz"
    with tarfile.open(arc, "w:gz") as tar:
        for member in ("demopack/__init__.py", "demopack/vendor/__init__.py"):
            body = b"X = 1\n"
            info = tarfile.TarInfo(member)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    spec = _spec(sha256="")
    store.install_from_file(spec, arc)
    assert (pack_dir(spec) / "demopack" / "vendor" / "__init__.py").exists()


def test_archive_missing_the_import_check_is_rejected(tmp_path):
    """A wrong-shaped archive must fail loudly at install, not at import time."""
    arc = tmp_path / "pack.tar.gz"
    with tarfile.open(arc, "w:gz") as tar:
        body = b"nope"
        info = tarfile.TarInfo("readme.txt")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    spec = _spec(sha256="")
    with pytest.raises(store.PackError) as exc:
        store.install_from_file(spec, arc)
    assert "demopack" in str(exc.value)
    assert not store.is_installed(spec)
    assert not complete_marker(spec).exists()
    status, err = store._status(spec)
    assert status == "error" and err


def test_pack_without_import_check_skips_verification(tmp_path):
    arc = tmp_path / "pack.tar.gz"
    with tarfile.open(arc, "w:gz") as tar:
        body = b"data"
        info = tarfile.TarInfo("weights.bin")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    spec = _spec(sha256="", import_check="")
    store.install_from_file(spec, arc)
    assert store.is_installed(spec)


def test_url_install_reports_progress(tmp_path, monkeypatch):
    """A pack is hundreds of MB — 'Downloading…' with no percentage reads as hung."""
    arc = tmp_path / "pack.tar.gz"
    digest = _make_archive(arc)
    spec = _spec(sha256=digest, url=arc.as_uri())

    seen: list[int | None] = []
    real_status = store._status

    def spy(target):
        if target.id == spec.id:
            seen.append(store._to_state(target).progress)
        return real_status(target)

    def fake_urlretrieve(url, filename, reporthook=None):
        """Mimic urlretrieve: fire the hook per block until the blocks cover total."""
        shutil.copyfile(arc, filename)
        total = arc.stat().st_size
        block = max(1, -(-total // 4))  # ceil, so the last block covers the tail
        for i in range(1, -(-total // block) + 1):
            reporthook(i, block, total)
            spy(spec)

    monkeypatch.setattr(store.urllib.request, "urlretrieve", fake_urlretrieve)
    store.install_from_url(spec)

    assert store.is_installed(spec)
    assert seen and seen[-1] == 100, f"expected progress to reach 100, saw {seen}"
    assert all(p is not None and 0 <= p <= 100 for p in seen)
    # The progress file is cleaned up once the install lands.
    assert store._to_state(spec).progress is None


def test_url_install_failure_clears_progress(tmp_path, monkeypatch):
    spec = _spec(sha256="0" * 64, url="https://example.invalid/p.tar.gz")

    def boom(url, filename, reporthook=None):
        reporthook(1, 10, 100)
        raise OSError("network down")

    monkeypatch.setattr(store.urllib.request, "urlretrieve", boom)
    with pytest.raises(OSError):
        store.install_from_url(spec)
    state = store._to_state(spec)
    assert state.status == "error" and state.progress is None


def test_remove(tmp_path):
    arc = tmp_path / "pack.tar.gz"
    _make_archive(arc)
    spec = _spec(sha256="")
    store.install_from_file(spec, arc)
    assert store.is_installed(spec)
    store.remove(spec)
    assert not store.is_installed(spec)
