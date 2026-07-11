"""Install / remove ML packs from an external URL or a local archive file.

An install: (optionally) verify the archive's SHA-256 against the catalog,
safe-extract it into a version-scoped dir, and write a ``.complete`` sentinel.
Nothing is considered installed without that sentinel, and no unverified code
is ever extracted when a checksum is pinned.
"""

from __future__ import annotations

import hashlib
import shutil
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from mlpacks.catalog import load_catalog
from mlpacks.models import PackSpec, PackState
from mlpacks.paths import complete_marker, error_file, pack_dir, pack_id_dir

# Pack ids whose install is running in this process (BackgroundTask).
_IN_PROGRESS: set[str] = set()


class PackError(Exception):
    """Install/remove failure."""


class PackIntegrityError(PackError):
    """The archive's checksum did not match the pinned catalog value."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _clear_error(spec: PackSpec) -> None:
    error_file(spec).unlink(missing_ok=True)


def _write_error(spec: PackSpec, msg: str) -> None:
    d = pack_id_dir(spec)
    d.mkdir(parents=True, exist_ok=True)
    error_file(spec).write_text(msg[:500])


def _install_archive(spec: PackSpec, archive: Path) -> None:
    if spec.sha256:
        digest = _sha256(archive)
        if digest != spec.sha256:
            raise PackIntegrityError(
                f"checksum mismatch for {spec.id}: expected {spec.sha256[:12]}…, "
                f"got {digest[:12]}…"
            )
    if not tarfile.is_tarfile(archive):
        raise PackError("pack must be a .tar.gz archive")
    dest = pack_dir(spec)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with tarfile.open(archive) as tar:
        # Python 3.12 'data' filter blocks path traversal, absolute paths,
        # device/special files, and unsafe links.
        tar.extractall(dest, filter="data")
    complete_marker(spec).write_text("ok")
    _clear_error(spec)


def install_from_url(spec: PackSpec) -> None:
    """Download from ``spec.url`` and install. Intended as a BackgroundTask."""
    if not spec.url:
        raise PackError(f"{spec.id} has no download URL")
    # Supply-chain guard: never execute code fetched from a URL without a
    # pinned checksum. The empty-sha256 allowance is local-file only (the admin
    # hand-delivered that archive).
    if not spec.sha256:
        raise PackError(
            f"{spec.id}: URL installs require a pinned sha256 in the catalog "
            "(use 'Install from file' for an unpinned archive you trust)"
        )
    _IN_PROGRESS.add(spec.id)
    _clear_error(spec)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".tar.gz") as tmp:
            tmp_path = Path(tmp.name)
        urllib.request.urlretrieve(spec.url, tmp_path)  # noqa: S310 (catalog-controlled URL)
        _install_archive(spec, tmp_path)
    except Exception as exc:  # noqa: BLE001 — surface any failure to the UI
        _write_error(spec, str(exc))
        raise
    finally:
        _IN_PROGRESS.discard(spec.id)
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def install_from_file(spec: PackSpec, archive: Path) -> None:
    """Install from an archive the admin already has on disk (offline path)."""
    _clear_error(spec)
    try:
        _install_archive(spec, archive)
    except Exception as exc:  # noqa: BLE001
        _write_error(spec, str(exc))
        raise


def remove(spec: PackSpec) -> None:
    shutil.rmtree(pack_id_dir(spec), ignore_errors=True)


def is_installed(spec: PackSpec) -> bool:
    return complete_marker(spec).exists()


def _status(spec: PackSpec) -> tuple[str, str | None]:
    if spec.id in _IN_PROGRESS:
        return "downloading", None
    if is_installed(spec):
        return "installed", None
    ef = error_file(spec)
    if ef.exists():
        return "error", ef.read_text().strip() or None
    return "available", None


def _to_state(spec: PackSpec) -> PackState:
    status, error = _status(spec)
    return PackState(
        id=spec.id,
        name=spec.name,
        description=spec.description,
        kind=spec.kind,
        version=spec.version,
        size_bytes=spec.size_bytes,
        platform=spec.platform,
        url=spec.url,
        import_check=spec.import_check,
        installed=(status == "installed"),
        status=status,
        error=error,
        url_installable=bool(spec.url and spec.sha256),
    )


def list_states() -> list[PackState]:
    return [_to_state(spec) for spec in load_catalog()]


def state_for(spec: PackSpec) -> PackState:
    return _to_state(spec)
