"""Pack build tooling: reproducible archives + catalog pinning.

The pinning regex rewrites corpus/ml_packs.yaml (a release-managed file), and
the archive layout is what mlpacks.store expects, so both are worth holding
still with tests even though this is build-time-only tooling.
"""

from __future__ import annotations

import importlib.util
import sys
import tarfile
import textwrap
from pathlib import Path

import pytest

from mlpacks import store
from mlpacks.models import PackSpec
from mlpacks.paths import pack_dir

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_ml_pack.py"


@pytest.fixture(scope="module")
def builder():
    spec = importlib.util.spec_from_file_location("build_ml_pack", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # @dataclass resolves its module via sys.modules
    try:
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.modules.pop(spec.name, None)


@pytest.fixture
def staging(tmp_path) -> Path:
    root = tmp_path / "stage"
    (root / "demopack").mkdir(parents=True)
    (root / "demopack" / "__init__.py").write_text("X = 1\n")
    (root / "demopack" / "data.bin").write_bytes(b"\x00\x01\x02")
    return root


def test_archive_has_no_wrapper_directory(builder, staging, tmp_path):
    """The pack's importable top level must sit at the archive root."""
    out = tmp_path / "pack.tar.gz"
    builder._write_tarball(staging, out)
    with tarfile.open(out) as tar:
        roots = {name.split("/")[0] for name in tar.getnames()}
    assert roots == {"demopack"}


def test_archive_is_reproducible(builder, staging, tmp_path):
    """Same inputs → same sha256, so a pinned checksum is verifiable."""
    a, b = tmp_path / "a.tar.gz", tmp_path / "b.tar.gz"
    builder._write_tarball(staging, a)
    builder._write_tarball(staging, b)
    assert builder._sha256(a) == builder._sha256(b)
    assert a.read_bytes() == b.read_bytes()


def test_built_archive_installs(builder, staging, tmp_path, monkeypatch):
    """End-to-end: what the builder emits is what the installer accepts."""
    monkeypatch.setenv("MLPACKS_DIR", str(tmp_path / "packs"))
    out = tmp_path / "pack.tar.gz"
    builder._write_tarball(staging, out)
    spec = PackSpec(
        id="demo", name="Demo", kind="parser", version="1.0.0",
        sha256=builder._sha256(out), import_check="demopack",
    )
    store.install_from_file(spec, out)
    assert store.is_installed(spec)
    assert (pack_dir(spec) / "demopack" / "__init__.py").exists()


def test_verify_import_rejects_a_wrong_recipe(builder, tmp_path):
    bad = tmp_path / "stage"
    (bad / "somethingelse").mkdir(parents=True)
    with pytest.raises(SystemExit, match="demopack"):
        builder._verify_import(bad, "demopack")


def test_checksum_manifest_accumulates_packs(builder, tmp_path):
    """Packs ship alongside the .dmg, so the manifest is how a recipient verifies."""
    a, b = tmp_path / "out" / "a.tar.gz", tmp_path / "out" / "b.tar.gz"
    a.parent.mkdir()
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    builder._record_checksum(a, "aa")
    builder._record_checksum(b, "bb")
    # Re-recording the same pack replaces its line rather than duplicating it.
    builder._record_checksum(a, "cc")

    lines = (tmp_path / "out" / "CHECKSUMS.txt").read_text().splitlines()
    assert lines == ["cc  a.tar.gz", "bb  b.tar.gz"]


# --- catalog pinning -------------------------------------------------------

CATALOG = textwrap.dedent(
    """\
    # leading comment
    packs:
      - id: native-pack
        name: Native
        kind: parser
        version: "1.0.0"
        size_bytes: 0
        platform: darwin-arm64
        url: ""
        sha256: ""
        import_check: nativemod

      - id: native-pack
        name: Native
        kind: parser
        version: "1.0.0"
        size_bytes: 0
        platform: darwin-x86_64
        url: ""
        sha256: ""
        import_check: nativemod
    """
)


@pytest.fixture
def catalog_file(builder, tmp_path, monkeypatch) -> Path:
    path = tmp_path / "ml_packs.yaml"
    path.write_text(CATALOG)
    monkeypatch.setattr(builder, "CATALOG_FILE", path)
    return path


def test_pin_touches_only_the_matching_platform(builder, catalog_file):
    import yaml

    builder._pin_catalog(
        "native-pack", "darwin-x86_64",
        url="https://example.invalid/p.tar.gz", sha256="a" * 64, size_bytes=123,
    )
    packs = yaml.safe_load(catalog_file.read_text())["packs"]
    arm = next(p for p in packs if p["platform"] == "darwin-arm64")
    intel = next(p for p in packs if p["platform"] == "darwin-x86_64")

    assert intel["sha256"] == "a" * 64
    assert intel["url"] == "https://example.invalid/p.tar.gz"
    assert intel["size_bytes"] == 123
    assert arm["sha256"] == "" and arm["url"] == "" and arm["size_bytes"] == 0
    assert "# leading comment" in catalog_file.read_text(), "comments must survive"


def test_pin_unknown_entry_fails_loudly(builder, catalog_file):
    with pytest.raises(SystemExit):
        builder._pin_catalog("native-pack", "linux-x86_64", url="u", sha256="s", size_bytes=1)


def test_resolve_spec_picks_this_platform(builder, catalog_file, monkeypatch):
    monkeypatch.setattr(builder, "_platform_token", lambda: "darwin-x86_64")
    assert builder._resolve_spec("native-pack")["platform"] == "darwin-x86_64"


def test_resolve_spec_refuses_an_unbuildable_platform(builder, catalog_file, monkeypatch):
    monkeypatch.setattr(builder, "_platform_token", lambda: "linux-x86_64")
    with pytest.raises(SystemExit, match="no catalog entry"):
        builder._resolve_spec("native-pack")
