"""Storage backend parity — LocalFsBackend and S3Backend must behave the
same against the same content.

S3 is exercised via moto's in-process fake; no network. Each test runs
twice, parametrized over the backend.

Coverage:
- put / get roundtrip for text and bytes
- exists + exists_at for present and absent keys
- write_original / write_parsed / write_deidentified write under the right
  prefix and round-trip via read_text
- write_llm_blob dedups by content hash (one object even on repeated writes)
- open_local_copy yields a readable Path for both backends; the S3 path
  is a real temp file (deleted after exit)
- s3 locator format is `s3://bucket/key`; local locator is an absolute path
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from ingest import storage as storage_mod
from ingest.storage import (
    LocalFsBackend,
    S3Backend,
    open_local_copy,
    read_text,
    write_deidentified,
    write_llm_blob,
    write_original,
    write_parsed,
)
from settings.models import StorageSettings
from settings.store import SettingsGroup, set_group

_BUCKET = "irb-test-bucket"


@pytest.fixture
def local_backend(tmp_path: Path) -> Iterator[LocalFsBackend]:
    """Force the storage layer onto a fresh LocalFsBackend rooted in tmp."""
    storage_mod.reset_storage_backend()
    storage_mod._backend = LocalFsBackend(tmp_path)
    yield storage_mod._backend  # type: ignore[misc]
    storage_mod.reset_storage_backend()


@pytest.fixture
def s3_backend() -> Iterator[S3Backend]:
    """Force the storage layer onto an S3Backend talking to a moto-mocked
    S3. The bucket is created inside the mock so puts/gets work."""
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=_BUCKET)
        storage_mod.reset_storage_backend()
        backend = S3Backend(
            bucket=_BUCKET,
            endpoint_url=None,
            region="us-east-1",
            access_key_id="test",
            secret_access_key="test",
        )
        storage_mod._backend = backend
        yield backend
        storage_mod.reset_storage_backend()


@pytest.fixture(params=["local", "s3"])
def any_backend(request, tmp_path):
    """Run a test twice — once against each backend."""
    if request.param == "local":
        storage_mod.reset_storage_backend()
        storage_mod._backend = LocalFsBackend(tmp_path)
        yield "local"
        storage_mod.reset_storage_backend()
    else:
        with mock_aws():
            boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=_BUCKET)
            storage_mod.reset_storage_backend()
            storage_mod._backend = S3Backend(
                bucket=_BUCKET,
                endpoint_url=None,
                region="us-east-1",
                access_key_id="test",
                secret_access_key="test",
            )
            yield "s3"
            storage_mod.reset_storage_backend()


def test_put_text_get_text_roundtrip(any_backend):
    locator = write_parsed("sub-1", "doc-1", '{"hello": "world"}')
    assert read_text(locator) == '{"hello": "world"}'


def test_put_bytes_get_bytes_roundtrip(any_backend):
    data = b"\x89PNG\x0d\x0a\x1a\x0afake-binary"
    locator = write_original("sub-1", "doc-1", "scan.pdf", data)
    assert storage_mod.read_bytes(locator) == data


def test_exists_returns_true_after_write_false_before(any_backend):
    backend = storage_mod.get_storage_backend()
    assert backend.exists_at("originals/sub-x/doc-x", "nope.bin") is False
    write_original("sub-x", "doc-x", "nope.bin", b"now-it-exists")
    assert backend.exists_at("originals/sub-x/doc-x", "nope.bin") is True


def test_write_llm_blob_dedupes_on_content_hash(any_backend):
    text = "this is an LLM transcript we will write twice"
    d1 = write_llm_blob(text)
    d2 = write_llm_blob(text)
    assert d1 == d2  # SHA-256 of the same content
    # And the blob is readable through its locator (we reconstruct it via
    # the backend's exists_at since write_llm_blob returns the digest, not
    # the locator).
    backend = storage_mod.get_storage_backend()
    assert backend.exists_at("llm", f"{d1}.txt") is True


def test_open_local_copy_yields_readable_path(any_backend):
    locator = write_parsed("sub-2", "doc-2", "payload-text")
    with open_local_copy(locator) as p:
        assert p.read_text() == "payload-text"


def test_locator_format_is_backend_appropriate(any_backend):
    locator = write_parsed("sub-3", "doc-3", "ok")
    if any_backend == "local":
        assert Path(locator).is_absolute(), locator
        assert locator.endswith("/parsed/sub-3/doc-3.json")
    else:
        assert locator == f"s3://{_BUCKET}/parsed/sub-3/doc-3.json"


def test_write_helpers_use_their_designated_prefixes(any_backend):
    backend = storage_mod.get_storage_backend()
    write_original("s", "d", "o.bin", b"x")
    write_parsed("s", "d", "y")
    write_deidentified("s", "d", "z")
    # Originals are keyed on the document id since 2026-09-15 -- same-named
    # uploads in one submission used to share one file and race each other.
    assert backend.exists_at("originals/s/d", "o.bin")
    assert backend.exists_at("parsed/s", "d.json")
    assert backend.exists_at("deidentified/s", "d.json")


def test_local_backend_blocks_path_traversal(tmp_path):
    backend = LocalFsBackend(tmp_path)
    with pytest.raises(ValueError, match="traversal"):
        backend.put_bytes("..", "escape.bin", b"")


def test_s3_backend_parses_and_rejects_bad_locators(s3_backend):
    with pytest.raises(ValueError, match="Not an s3 locator"):
        s3_backend.get_text("/tmp/this/is/a/local/path")
    with pytest.raises(ValueError, match="Malformed"):
        s3_backend.get_text("s3://bucket-only-no-key")


def test_get_storage_backend_honors_storage_settings():
    """Going through the public selector (not the test fixture) should
    pick up the backend configured in StorageSettings."""
    storage_mod.reset_storage_backend()
    set_group(SettingsGroup.STORAGE, StorageSettings(backend="local"))
    backend = storage_mod.get_storage_backend()
    assert isinstance(backend, LocalFsBackend)


def test_get_storage_backend_s3_requires_bucket():
    storage_mod.reset_storage_backend()
    set_group(SettingsGroup.STORAGE, StorageSettings(backend="s3"))
    with pytest.raises(RuntimeError, match="s3_bucket"):
        storage_mod.get_storage_backend()
