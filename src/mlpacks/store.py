"""Install / remove ML packs from an external URL or a local archive file.

An install: (optionally) verify the archive's SHA-256 against the catalog,
safe-extract it into a version-scoped dir, normalise the layout, verify the
pack's ``import_check`` module actually resolves, and only then write a
``.complete`` sentinel. Nothing is considered installed without that sentinel,
and no unverified code is ever extracted when a checksum is pinned.

Both tar (``.tar.gz`` / ``.tgz`` / ``.tar``) and zip archives are accepted —
an admin building a pack by hand reaches for whichever archiver is closest,
and Finder's right-click → Compress produces a zip.
"""

from __future__ import annotations

import hashlib
import importlib.machinery
import shutil
import stat
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from mlpacks.catalog import load_catalog
from mlpacks.models import PackSpec, PackState
from mlpacks.paths import complete_marker, error_file, pack_dir, pack_id_dir, progress_file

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


def _clear_progress(spec: PackSpec) -> None:
    progress_file(spec).unlink(missing_ok=True)


def _read_progress(spec: PackSpec) -> int | None:
    try:
        return int(progress_file(spec).read_text().strip())
    except (OSError, ValueError):
        return None


def _progress_hook(spec: PackSpec):
    """urlretrieve reporthook that records percent-complete for the admin UI.

    Packs run to hundreds of MB; without this the UI shows a bare
    "Downloading…" for minutes and reads as hung.
    """
    path = progress_file(spec)
    path.parent.mkdir(parents=True, exist_ok=True)
    last = -1

    def hook(blocks: int, block_size: int, total_size: int) -> None:
        nonlocal last
        if total_size <= 0:
            return
        pct = min(100, int(blocks * block_size * 100 / total_size))
        if pct != last:
            last = pct
            path.write_text(str(pct))

    return hook


def _write_error(spec: PackSpec, msg: str) -> None:
    d = pack_id_dir(spec)
    d.mkdir(parents=True, exist_ok=True)
    error_file(spec).write_text(msg[:500])


ARCHIVE_FORMATS = "a .tar.gz, .tgz, .tar, or .zip archive"

# Finder's "Compress" and macOS tar sprinkle these through an archive; they are
# never part of a pack and would defeat the single-wrapper-dir detection below.
_MAC_CRUFT = ("__MACOSX", ".DS_Store")


def _zip_member_mode(info: zipfile.ZipInfo) -> int:
    """Unix mode from a zip entry, or 0 for archives written without one."""
    return info.external_attr >> 16


def _check_zip_member(info: zipfile.ZipInfo, dest: Path) -> None:
    """zipfile has no ``filter="data"``; enforce the same guarantees by hand."""
    mode = _zip_member_mode(info)
    kind = stat.S_IFMT(mode)
    if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise PackError(
            f"refusing to extract {info.filename!r}: only regular files and "
            "directories are allowed in a pack (no symlinks or device nodes)"
        )
    target = (dest / info.filename).resolve()
    if not target.is_relative_to(dest.resolve()):
        raise PackError(f"refusing to extract {info.filename!r}: path escapes the pack directory")


def _extract_zip(archive: Path, dest: Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        # Validate every member before writing anything, so a hostile archive
        # cannot leave a half-extracted tree behind.
        for info in members:
            _check_zip_member(info, dest)
        for info in members:
            target = dest / info.filename
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            perms = _zip_member_mode(info) & 0o777
            if perms:
                # Zip is the only format that silently drops the executable bit,
                # which would break a pack's bundled native tools.
                target.chmod(perms)


def _extract(archive: Path, dest: Path) -> None:
    if tarfile.is_tarfile(archive):
        try:
            with tarfile.open(archive) as tar:
                # Python 3.12 'data' filter blocks path traversal, absolute
                # paths, device/special files, and unsafe links.
                tar.extractall(dest, filter="data")
        except tarfile.TarError as exc:
            # Surface a rejected member as a PackError like the zip path does,
            # so the upload endpoint answers 422 rather than 500.
            raise PackError(f"unsafe or corrupt tar archive: {exc}") from exc
    elif zipfile.is_zipfile(archive):
        _extract_zip(archive, dest)
    else:
        raise PackError(f"unrecognised archive: a pack must be {ARCHIVE_FORMATS}")


def _prune_mac_cruft(root: Path) -> None:
    for path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.name not in _MAC_CRUFT and not path.name.startswith("._"):
            continue
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


def _module_present(root: Path, module: str) -> bool:
    """Would ``import <module>`` resolve with ``root`` on sys.path?"""
    importlib.invalidate_caches()
    return importlib.machinery.PathFinder().find_spec(module, [str(root)]) is not None


def _flatten_single_wrapper(dest: Path, module: str) -> bool:
    """Lift a lone wrapper directory's contents up to the pack root.

    ``tar -czf pack.tar.gz my-build/`` nests everything one level too deep.
    Activation puts the pack dir itself on ``sys.path``, so without this the
    pack installs "successfully" and is then import-invisible.
    """
    entries = list(dest.iterdir())
    if len(entries) != 1 or not entries[0].is_dir():
        return False
    wrapper = entries[0]
    if not _module_present(wrapper, module):
        return False
    for child in list(wrapper.iterdir()):
        shutil.move(str(child), str(dest / child.name))
    wrapper.rmdir()
    return True


def _verify_layout(spec: PackSpec, dest: Path) -> None:
    """Fail the install now if the pack could never import, rather than at use."""
    if not spec.import_check:
        return
    if _module_present(dest, spec.import_check):
        return
    if _flatten_single_wrapper(dest, spec.import_check):
        return
    found = sorted(p.name for p in dest.iterdir())[:10] or ["(empty)"]
    raise PackError(
        f"{spec.id}: the archive does not provide {spec.import_check!r} at its root. "
        f"Found: {', '.join(found)}. A pack must be an archive of the *contents* of "
        f"a site-packages-style directory, so that {spec.import_check!r} sits at the "
        "top level."
    )


def _install_archive(spec: PackSpec, archive: Path) -> None:
    """Extract and validate into staging, then swap.

    The old order was destroy-then-extract, which meant any rejection -- a
    checksum mismatch, an unrecognised archive, a wrong layout -- destroyed a
    working install. An admin who fed the Components tab the wrong file lost a
    working embedding pack and was left with an `error.txt`. Nothing about
    extracting first is harder; the old order simply had no reason.
    """
    if spec.sha256:
        digest = _sha256(archive)
        if digest != spec.sha256:
            raise PackIntegrityError(
                f"checksum mismatch for {spec.id}: expected {spec.sha256[:12]}…, "
                f"got {digest[:12]}…"
            )

    dest = pack_dir(spec)
    staging = dest.with_name(dest.name + ".staging")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        _extract(archive, staging)
        _prune_mac_cruft(staging)
        _verify_layout(spec, staging)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    # Only now is the existing install touched. The window between these two
    # lines is the only moment a pack is absent, and nothing can fail in it.
    previous = dest.with_name(dest.name + ".previous")
    shutil.rmtree(previous, ignore_errors=True)
    if dest.exists():
        dest.rename(previous)
    staging.rename(dest)
    shutil.rmtree(previous, ignore_errors=True)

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
        urllib.request.urlretrieve(  # noqa: S310 (catalog-controlled URL)
            spec.url, tmp_path, reporthook=_progress_hook(spec)
        )
        _install_archive(spec, tmp_path)
    except Exception as exc:  # noqa: BLE001 — surface any failure to the UI
        _write_error(spec, str(exc))
        raise
    finally:
        _IN_PROGRESS.discard(spec.id)
        _clear_progress(spec)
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
        progress=_read_progress(spec) if status == "downloading" else None,
    )


def list_states() -> list[PackState]:
    return [_to_state(spec) for spec in load_catalog()]


def state_for(spec: PackSpec) -> PackState:
    return _to_state(spec)
