"""The URL install path accepts every archive format the file path accepts.

`install_from_file` already had a plain-`.tar` test; `install_from_url` did not,
and it is the path that downloads to a temp file named `.tar.gz` regardless of
what the URL actually serves. These pin that the format is detected from
CONTENT, not from the temp file's name or the URL's suffix.

Also pins the scheme normalization: a catalog `url` of `example.org/p.tar`
should be fetched as `https://example.org/p.tar` rather than failing in
urllib with an opaque "unknown url type".
"""

from __future__ import annotations

import hashlib
import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from mlpacks import store
from mlpacks.models import PackSpec
from mlpacks.paths import pack_dir


def _spec(**kw) -> PackSpec:
    base = dict(
        id="demopack",
        name="Demo",
        kind="parser",
        version="1.0.0",
        import_check="demopack",
    )
    base.update(kw)
    return PackSpec(**base)


def _plain_tar(dest: Path) -> str:
    with tarfile.open(dest, "w") as tar:  # no compression
        body = b"X = 1\n"
        info = tarfile.TarInfo("demopack/__init__.py")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def _zip(dest: Path) -> str:
    with zipfile.ZipFile(dest, "w") as zf:
        zf.writestr("demopack/__init__.py", "X = 1\n")
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def _targz(dest: Path) -> str:
    with tarfile.open(dest, "w:gz") as tar:
        body = b"X = 1\n"
        info = tarfile.TarInfo("demopack/__init__.py")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    return hashlib.sha256(dest.read_bytes()).hexdigest()


@pytest.fixture()
def fake_urlretrieve(monkeypatch, tmp_path):
    """Serve a local file as if downloaded, recording the URL asked for."""
    seen: dict = {}

    def _retrieve(url, target, reporthook=None):
        seen["url"] = url
        Path(target).write_bytes(seen["payload"].read_bytes())
        return target, None

    monkeypatch.setattr(store.urllib.request, "urlretrieve", _retrieve)
    return seen


@pytest.mark.parametrize(
    "name,builder",
    [("pack.tar", _plain_tar), ("pack.tar.gz", _targz), ("pack.zip", _zip)],
)
def test_url_install_accepts_every_format(tmp_path, fake_urlretrieve, name, builder):
    archive = tmp_path / name
    digest = builder(archive)
    fake_urlretrieve["payload"] = archive

    spec = _spec(url=f"https://example.invalid/{name}", sha256=digest)
    store.install_from_url(spec)

    assert store.is_installed(spec)
    assert (pack_dir(spec) / "demopack" / "__init__.py").exists()


def test_url_without_scheme_is_fetched_over_https(tmp_path, fake_urlretrieve):
    archive = tmp_path / "pack.tar"
    digest = _plain_tar(archive)
    fake_urlretrieve["payload"] = archive

    spec = _spec(url="example.invalid/pack.tar", sha256=digest)
    store.install_from_url(spec)

    assert fake_urlretrieve["url"] == "https://example.invalid/pack.tar"
    assert store.is_installed(spec)


def test_explicit_http_url_is_not_upgraded(tmp_path, fake_urlretrieve):
    """Only supply a MISSING scheme; never silently change one the operator set."""
    archive = tmp_path / "pack.tar"
    digest = _plain_tar(archive)
    fake_urlretrieve["payload"] = archive

    spec = _spec(url="http://mirror.internal/pack.tar", sha256=digest)
    store.install_from_url(spec)

    assert fake_urlretrieve["url"] == "http://mirror.internal/pack.tar"


def test_file_url_is_not_rewritten(tmp_path, fake_urlretrieve):
    """An air-gapped operator pointing at a local mirror must keep file://."""
    archive = tmp_path / "pack.tar"
    digest = _plain_tar(archive)
    fake_urlretrieve["payload"] = archive

    spec = _spec(url=f"file://{archive}", sha256=digest)
    store.install_from_url(spec)

    assert fake_urlretrieve["url"] == f"file://{archive}"
