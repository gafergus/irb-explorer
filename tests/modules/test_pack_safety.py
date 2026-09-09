"""A rejected install must leave the working install alone.

Reproduces a real incident: an admin fed a `.kbbundle.json.gz` to the
Components tab, `_extract` raised "unrecognised archive", and the working
embedding pack was already deleted -- because the old code removed the
destination before it ever looked at the archive. The pack directory was left
holding nothing but `error.txt`.
"""

import tarfile

import pytest

from mlpacks import store
from mlpacks.models import PackSpec
from mlpacks.paths import complete_marker, pack_dir


@pytest.fixture(autouse=True)
def _packs_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MLPACKS_DIR", str(tmp_path / "packs"))
    yield


@pytest.fixture
def spec():
    return PackSpec(
        id="demo-pack",
        name="Demo Pack",
        kind="parser",
        version="1.0.0",
        import_check="demo_module",
    )


def _good_archive(tmp_path, name="good.tar.gz"):
    payload = tmp_path / "demo_module"
    payload.mkdir(exist_ok=True)
    (payload / "__init__.py").write_text("VALUE = 1\n")
    archive = tmp_path / name
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(payload, arcname="demo_module")
    return archive


def test_a_good_install_works(spec, tmp_path):
    store.install_from_file(spec, _good_archive(tmp_path))
    assert store.is_installed(spec)


def test_a_rejected_archive_leaves_the_working_pack_intact(spec, tmp_path):
    """The incident, as a test."""
    store.install_from_file(spec, _good_archive(tmp_path))
    assert store.is_installed(spec)

    not_an_archive = tmp_path / "TU HRPP Policies.kbbundle.json.gz"
    not_an_archive.write_bytes(b'{"bundle_version": 1}')

    with pytest.raises(Exception):
        store.install_from_file(spec, not_an_archive)

    assert store.is_installed(spec), "the working pack was destroyed by a failed install"
    assert (pack_dir(spec) / "demo_module" / "__init__.py").read_text() == "VALUE = 1\n"


def test_an_archive_failing_layout_verification_also_leaves_it_intact(spec, tmp_path):
    """Rejection at `_verify_layout` is later than rejection at `_extract`,
    and must be just as harmless.

    `is_installed` alone was the easy half — and the weaker half, because this
    rejection happens LATER: the archive has already been unpacked somewhere
    by the time the layout is judged, so "the completion marker survived" is
    consistent with a working pack that has been half overwritten. Its
    `_extract` sibling asserts contents; so does this one now.

    Mutation: have `_verify_layout` reject after moving the staged tree into
    place rather than before. The marker still says installed, `demo_module/
    __init__.py` is gone or holds the junk archive's file, and only this line
    notices.
    """
    store.install_from_file(spec, _good_archive(tmp_path))

    wrong = tmp_path / "wrong.tar.gz"
    junk = tmp_path / "not_demo_module"
    junk.mkdir()
    (junk / "x.py").write_text("")
    with tarfile.open(wrong, "w:gz") as tar:
        tar.add(junk, arcname="not_demo_module")

    with pytest.raises(Exception):
        store.install_from_file(spec, wrong)

    assert store.is_installed(spec)
    assert (pack_dir(spec) / "demo_module" / "__init__.py").read_text() == "VALUE = 1\n"
    # And the rejected archive left nothing of its own behind.
    assert not (pack_dir(spec) / "not_demo_module").exists()


def test_a_successful_reinstall_replaces_the_old_tree(spec, tmp_path):
    """Validate-before-replace must not turn into never-replace."""
    store.install_from_file(spec, _good_archive(tmp_path))

    payload = tmp_path / "demo_module"
    (payload / "__init__.py").write_text("VALUE = 2\n")
    second = tmp_path / "second.tar.gz"
    with tarfile.open(second, "w:gz") as tar:
        tar.add(payload, arcname="demo_module")

    store.install_from_file(spec, second)
    assert (pack_dir(spec) / "demo_module" / "__init__.py").read_text() == "VALUE = 2\n"


def test_no_staging_directory_survives_a_failure(spec, tmp_path):
    """A half-extracted 800 MB pack would still eat the user's disk."""
    store.install_from_file(spec, _good_archive(tmp_path))
    bad = tmp_path / "bad.gz"
    bad.write_bytes(b"nope")
    with pytest.raises(Exception):
        store.install_from_file(spec, bad)
    leftovers = [p.name for p in pack_dir(spec).parent.iterdir() if ".staging" in p.name]
    assert leftovers == []


def test_the_size_cap_admits_the_packs_that_actually_ship() -> None:
    """The cap must be measured against real artefacts, not guessed.

    Its first value was 256 MiB, picked without checking, and it rejected both
    docling packs with a 422 -- 281 MB on Apple Silicon, 341 MB on Intel. The
    parser add-on could not be installed on any machine, and the failure
    surfaced as an unexplained 422 in front of a customer.

    The numbers below are the real pack sizes as of 2026-09-08. This is a
    reminder with teeth: lower the cap under them and this fails here rather
    than at an install.
    """
    from modules.pack import MAX_PACK_BYTES

    largest_shipping_pack = 497 * 1024 * 1024  # whisper-small-en, x86_64
    assert MAX_PACK_BYTES > largest_shipping_pack, (
        f"MAX_PACK_BYTES ({MAX_PACK_BYTES // 1024 // 1024} MiB) is below the "
        f"largest pack that ships ({largest_shipping_pack // 1024 // 1024} MB). "
        "Installing it would 422. Measure the artefacts before lowering this."
    )


def test_the_request_body_cap_leaves_room_for_the_largest_pack() -> None:
    """The middleware cap sits above the pack cap, deliberately.

    A pack at exactly MAX_PACK_BYTES still arrives inside a multipart envelope
    with headers and boundaries around it. If the body cap were equal, a
    legal pack would be refused by the transport before the installer ever saw
    it -- and the message would blame the request, not the size.
    """
    from api.body_limit import MAX_REQUEST_BODY_BYTES
    from modules.pack import MAX_PACK_BYTES

    assert MAX_REQUEST_BODY_BYTES > MAX_PACK_BYTES
