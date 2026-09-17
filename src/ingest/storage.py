"""Backend-agnostic blob storage.

Two backends:
- LocalFsBackend writes under `Settings.storage_dir` (the development +
  on-prem default).
- S3Backend writes to any S3-compatible endpoint (DO Spaces, MinIO, Ceph,
  NetApp StorageGRID, R2). Selected at runtime via `StorageSettings.backend`
  from the admin panel.

The DB stores opaque **locators**, not paths:
- Local locator: absolute filesystem path string.
- S3 locator: `s3://bucket/key`.

Callers go through the helper functions below (`write_original`,
`write_parsed`, `write_deidentified`, `write_llm_blob`, `read_text`,
`open_local_copy`) — never hand-build paths or instantiate backends
directly. Code that needs a real `Path` (docling for PDF parsing) uses
`open_local_copy()` as a context manager; the local backend yields the
original path with no copy, while S3 downloads to a temp file and cleans
up on exit.
"""

from __future__ import annotations

import contextlib
import hashlib
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

from config import get_settings
from uploads import safe_filename


class StorageBackend(Protocol):
    """Locator-keyed blob storage. Concrete backends produce locators on
    write and resolve them on read."""

    name: str

    def put_bytes(self, prefix: str, key: str, data: bytes) -> str: ...
    def put_text(self, prefix: str, key: str, text: str) -> str: ...
    def get_bytes(self, locator: str) -> bytes: ...
    def get_text(self, locator: str) -> str: ...
    def exists(self, locator: str) -> bool: ...
    def exists_at(self, prefix: str, key: str) -> bool: ...
    def locator_at(self, prefix: str, key: str) -> str: ...
    def delete(self, locator: str) -> None: ...

    @contextlib.contextmanager
    def open_local_copy(self, locator: str) -> Iterator[Path]: ...


class LocalFsBackend:
    """Filesystem backend rooted at `Settings.storage_dir`."""

    name = "local"

    def __init__(self, root: Path) -> None:
        self._root = root.expanduser().resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, prefix: str, key: str) -> Path:
        target = (self._root / prefix / key).resolve()
        root_str = str(self._root)
        if not (str(target) == root_str or str(target).startswith(root_str + "/")):
            raise ValueError(
                f"Path traversal blocked: prefix={prefix!r} key={key!r}"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def _locator_path(self, locator: str) -> Path:
        """Resolve a stored locator without allowing the DB to name any file
        outside this backend's root."""
        target = Path(locator).expanduser().resolve()
        if not target.is_relative_to(self._root):
            raise ValueError("local storage locator escapes the configured root")
        return target

    def put_bytes(self, prefix: str, key: str, data: bytes) -> str:
        p = self._path(prefix, key)
        p.write_bytes(data)
        return str(p)

    def put_text(self, prefix: str, key: str, text: str) -> str:
        p = self._path(prefix, key)
        p.write_text(text)
        return str(p)

    def get_bytes(self, locator: str) -> bytes:
        return self._locator_path(locator).read_bytes()

    def get_text(self, locator: str) -> str:
        return self._locator_path(locator).read_text()

    def exists(self, locator: str) -> bool:
        return self._locator_path(locator).exists()

    def exists_at(self, prefix: str, key: str) -> bool:
        return self._path(prefix, key).exists()

    def locator_at(self, prefix: str, key: str) -> str:
        return str(self._path(prefix, key))

    def delete(self, locator: str) -> None:
        self._locator_path(locator).unlink(missing_ok=True)

    @contextlib.contextmanager
    def open_local_copy(self, locator: str) -> Iterator[Path]:
        yield self._locator_path(locator)


class S3Backend:
    """S3-compatible backend. Authenticates with explicit creds if provided,
    else falls through to boto3's standard credential chain (env vars / IAM
    role / shared profile)."""

    name = "s3"

    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None,
        region: str | None,
        access_key_id: str | None,
        secret_access_key: str | None,
    ) -> None:
        import boto3  # lazy import — dev envs may not have boto3 yet

        self._bucket = bucket
        client_kwargs: dict[str, object] = {}
        if endpoint_url:
            client_kwargs["endpoint_url"] = endpoint_url
        if region:
            client_kwargs["region_name"] = region
        if access_key_id and secret_access_key:
            client_kwargs["aws_access_key_id"] = access_key_id
            client_kwargs["aws_secret_access_key"] = secret_access_key
        self._client = boto3.client("s3", **client_kwargs)

    def _parse(self, locator: str) -> tuple[str, str]:
        if not locator.startswith("s3://"):
            raise ValueError(f"Not an s3 locator: {locator!r}")
        rest = locator[len("s3://") :]
        bucket, _, key = rest.partition("/")
        if not bucket or not key:
            raise ValueError(f"Malformed s3 locator: {locator!r}")
        if bucket != self._bucket:
            raise ValueError("s3 locator names a bucket outside this backend")
        return bucket, key

    def _full_key(self, prefix: str, key: str) -> str:
        return f"{prefix.strip('/')}/{key.lstrip('/')}"

    def put_bytes(self, prefix: str, key: str, data: bytes) -> str:
        full_key = self._full_key(prefix, key)
        self._client.put_object(Bucket=self._bucket, Key=full_key, Body=data)
        return f"s3://{self._bucket}/{full_key}"

    def put_text(self, prefix: str, key: str, text: str) -> str:
        return self.put_bytes(prefix, key, text.encode("utf-8"))

    def get_bytes(self, locator: str) -> bytes:
        bucket, key = self._parse(locator)
        resp = self._client.get_object(Bucket=bucket, Key=key)
        return resp["Body"].read()

    def get_text(self, locator: str) -> str:
        return self.get_bytes(locator).decode("utf-8")

    def exists(self, locator: str) -> bool:
        from botocore.exceptions import ClientError

        bucket, key = self._parse(locator)
        try:
            self._client.head_object(Bucket=bucket, Key=key)
            return True
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise

    def exists_at(self, prefix: str, key: str) -> bool:
        return self.exists(self.locator_at(prefix, key))

    def locator_at(self, prefix: str, key: str) -> str:
        return f"s3://{self._bucket}/{self._full_key(prefix, key)}"

    def delete(self, locator: str) -> None:
        bucket, key = self._parse(locator)
        # S3 delete_object is idempotent — no error for missing keys.
        self._client.delete_object(Bucket=bucket, Key=key)

    @contextlib.contextmanager
    def open_local_copy(self, locator: str) -> Iterator[Path]:
        data = self.get_bytes(locator)
        # delete=False on the tempfile so we can read it back outside the
        # `with`; we clean up in the finally block.
        with tempfile.NamedTemporaryFile(delete=False, suffix=".tmp") as fh:
            fh.write(data)
            tmp_path = Path(fh.name)
        try:
            yield tmp_path
        finally:
            tmp_path.unlink(missing_ok=True)


_backend: StorageBackend | None = None


def get_storage_backend() -> StorageBackend:
    """Lazily build (and cache) the backend from StorageSettings.

    Falls back to LocalFsBackend if the settings store is not reachable
    yet (e.g. first-run before SETTINGS_ENCRYPTION_KEY is provisioned).
    """
    global _backend
    if _backend is not None:
        return _backend

    from settings.models import StorageSettings
    from settings.store import SettingsGroup, get_group

    try:
        cfg = get_group(SettingsGroup.STORAGE)
    except RuntimeError:
        # SETTINGS_ENCRYPTION_KEY missing — degrade to local so dev / first-
        # run flows still work. Production deployments set the key before
        # serving any traffic, so this branch is bounded to local dev.
        cfg = StorageSettings()

    assert isinstance(cfg, StorageSettings)

    if cfg.backend == "local":
        _backend = LocalFsBackend(get_settings().storage_dir)
    elif cfg.backend == "s3":
        if not cfg.s3_bucket:
            raise RuntimeError(
                "StorageSettings.backend='s3' requires s3_bucket; configure "
                "via the admin panel before switching backend."
            )
        _backend = S3Backend(
            bucket=cfg.s3_bucket,
            endpoint_url=cfg.s3_endpoint_url,
            region=cfg.s3_region,
            access_key_id=cfg.s3_access_key_id,
            secret_access_key=cfg.s3_secret_access_key,
        )
    else:
        raise RuntimeError(f"Unknown storage backend: {cfg.backend!r}")
    return _backend


def reset_storage_backend() -> None:
    """Test hook + admin-panel post-save hook: drop the cached backend so
    the next call rebuilds it against the new settings."""
    global _backend
    _backend = None


def write_original(
    submission_id: str, document_id: str, filename: str, data: bytes
) -> str:
    """Persist an uploaded original document. Returns a locator suitable for
    storing on `Document.original_path`.

    Keyed on the DOCUMENT id, like `parsed/` and `deidentified/` always were.
    Until 2026-09-15 this was keyed on the filename alone, so two documents
    with the same name in one submission shared one file: a concurrent upload
    rewrote it while the earlier parse was reading (pdfminer then decoded the
    header with its fallback font and every glyph came out shifted by one),
    four parallel uploads made one parse fail with "No /Root object", and --
    silently -- uploading a different file under an already-used name replaced
    the earlier document's bytes on disk while its row went on pointing at
    them. The filename stays as the leaf so a download still carries it.
    """
    return get_storage_backend().put_bytes(
        f"originals/{submission_id}/{document_id}", safe_filename(filename), data
    )


def write_parsed(submission_id: str, document_id: str, json_str: str) -> str:
    """Persist the docling-parsed JSON for a document. Returns the locator
    for `Document.parsed_path`."""
    return get_storage_backend().put_text(
        f"parsed/{submission_id}", f"{document_id}.json", json_str
    )


def write_deidentified(submission_id: str, document_id: str, json_str: str) -> str:
    """Persist the de-identified JSON. Returns the locator for
    `Document.deidentified_path`."""
    return get_storage_backend().put_text(
        f"deidentified/{submission_id}", f"{document_id}.json", json_str
    )


def write_kb_original(kb_document_id: str, filename: str, data: bytes) -> str:
    """Persist an uploaded knowledge-base document.

    KB documents live under their own prefix rather than `originals/` because
    they belong to the institution, not to a submission — `Document.
    submission_id` is NOT NULL and every helper above keys on it.
    """
    return get_storage_backend().put_bytes(
        f"kb/{kb_document_id}", safe_filename(filename), data
    )


def write_kb_parsed(kb_document_id: str, json_str: str) -> str:
    """Persist the parsed JSON for a KB document."""
    return get_storage_backend().put_text(
        f"kb/{kb_document_id}", "parsed.json", json_str
    )


def write_kb_deidentified(kb_document_id: str, json_str: str) -> str:
    """Persist the de-identified JSON for a KB document.

    Only this text is ever chunked and embedded — never the original. Same
    rule `assemble_submission_text` follows for submissions.
    """
    return get_storage_backend().put_text(
        f"kb/{kb_document_id}", "deidentified.json", json_str
    )


def write_llm_blob(text: str) -> str:
    """Write an LLM call transcript keyed by SHA-256 of the content; returns
    the digest (which is what `llm_calls.input_hash` / `output_hash` store).
    Dedups across calls — identical content is written exactly once."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    backend = get_storage_backend()
    if not backend.exists_at("llm", f"{digest}.txt"):
        backend.put_text("llm", f"{digest}.txt", text)
    return digest


def read_llm_blob(digest: str) -> str:
    """Read an LLM transcript by the digest `llm_calls` stores.

    The inverse of `write_llm_blob`. A locator is backend-specific -- an
    absolute path locally, an ``s3://`` URL otherwise -- so it is asked for
    rather than reconstructed. Guessing it produced a cache that silently
    never hit.
    """
    backend = get_storage_backend()
    return backend.get_text(backend.locator_at("llm", f"{digest}.txt"))


def read_text(locator: str) -> str:
    """Read a stored text blob by its locator."""
    return get_storage_backend().get_text(locator)


def read_bytes(locator: str) -> bytes:
    """Read a stored binary blob by its locator."""
    return get_storage_backend().get_bytes(locator)


@contextlib.contextmanager
def open_local_copy(locator: str) -> Iterator[Path]:
    """Yield a real filesystem `Path` to read the blob from. Local backend
    is a no-op yield; S3 downloads to a temp file and cleans up on exit.

    Use this whenever you need a `Path` to hand to a library that doesn't
    speak bytes (e.g. docling's PDF parser).
    """
    with get_storage_backend().open_local_copy(locator) as p:
        yield p


# Retention sweep — src/retention/sweeper.py walks documents and llm_calls
# by created_at/timestamp, calls backend.delete() for each blob locator past
# the configured window, and tombstones the owning row with retention_purged_at.
