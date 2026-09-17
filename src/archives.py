"""Verify an archive, extract it safely, and only then replace what is there.

This is `mlpacks/store.py`'s install machinery with the ML-pack vocabulary
taken out of it, because a second consumer arrived: a module pack
(`modules/pack.py`) is the same problem with higher stakes. An ML pack is a
parser or a model; a module pack is **executable application code with its own
alembic chain**, so a looser path here would be arbitrary code execution
against the institution's own install. Two implementations of "is this archive
safe" is how the second one ends up being the loose one — so there is one, and
both callers pass their own layout check into it.

Three guarantees, and each of them was a bug first:

- **A pinned checksum is verified before anything is written.** The caller
  decides whether one is required; :func:`install_archive` only decides that a
  pinned one must match.
- **Nothing is extracted that is not a regular file or a directory**, and
  nothing lands outside the destination. tar gets Python 3.12's ``data``
  filter; zip has no such filter, so `_check_zip_member` enforces the same
  guarantees by hand.
- **Validate into staging, then swap.** The old order in `mlpacks/store.py`
  was destroy-then-extract, and an admin who fed the Components tab the wrong
  file lost a working install. The destination is touched only after the
  archive has been extracted, pruned and validated, and the window in which it
  is absent contains nothing that can fail.
"""

from __future__ import annotations

import hashlib
import importlib.machinery
import shutil
import stat
import tarfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

#: What an archive may be, in the words the error messages use.
ARCHIVE_FORMATS = "a .tar.gz, .tgz, .tar, or .zip archive"

#: Finder's "Compress" and macOS tar sprinkle these through an archive; they are
#: never part of a pack and would defeat the single-wrapper-dir detection below.
_MAC_CRUFT = ("__MACOSX", ".DS_Store")

#: The two names :func:`install_archive` puts BESIDE a destination while it is
#: working: the extracted-but-not-yet-live tree, and the outgoing one during the
#: swap. Both are removed on the way out of a normal install and on the way out
#: of a failed one — but not out of a killed one, and a process can be killed
#: mid-install. They are named here rather than spelled inline because the
#: directory they land in is also somebody's scan target: `modules/registry.py`
#: reads `installed_root()` and must know these are debris rather than a pack
#: filed under a name it has never heard of.
STAGING_SUFFIX = ".staging"
PREVIOUS_SUFFIX = ".previous"

#: Everything a killed install can leave behind next to a pack.
LEFTOVER_SUFFIXES = (STAGING_SUFFIX, PREVIOUS_SUFFIX)


class ArchiveError(Exception):
    """The archive is not one we will install."""


class IntegrityError(ArchiveError):
    """The archive's checksum did not match the pinned catalog value."""


@dataclass(frozen=True, slots=True)
class ArchiveLimits:
    """Resource ceilings checked before any archive member is extracted."""

    max_members: int = 100_000
    max_uncompressed_bytes: int = 8 * 1024 * 1024 * 1024
    max_compression_ratio: int = 250


DEFAULT_ARCHIVE_LIMITS = ArchiveLimits()
MODULE_PACK_LIMITS = ArchiveLimits(
    max_members=50_000,
    max_uncompressed_bytes=2 * 1024 * 1024 * 1024,
    max_compression_ratio=200,
)
ML_PACK_LIMITS = ArchiveLimits(
    max_members=500_000,
    max_uncompressed_bytes=12 * 1024 * 1024 * 1024,
    max_compression_ratio=250,
)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _zip_member_mode(info: zipfile.ZipInfo) -> int:
    """Unix mode from a zip entry, or 0 for archives written without one."""
    return info.external_attr >> 16


def _check_zip_member(info: zipfile.ZipInfo, dest: Path) -> None:
    """zipfile has no ``filter="data"``; enforce the same guarantees by hand."""
    mode = _zip_member_mode(info)
    kind = stat.S_IFMT(mode)
    if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise ArchiveError(
            f"refusing to extract {info.filename!r}: only regular files and "
            "directories are allowed in a pack (no symlinks or device nodes)"
        )
    if info.flag_bits & 0x1:
        raise ArchiveError(f"refusing to extract encrypted member {info.filename!r}")
    target = (dest / info.filename).resolve()
    if not target.is_relative_to(dest.resolve()):
        raise ArchiveError(
            f"refusing to extract {info.filename!r}: path escapes the pack directory"
        )


def _check_resource_limits(
    archive: Path, *, members: int, expanded_bytes: int, limits: ArchiveLimits
) -> None:
    if members > limits.max_members:
        raise ArchiveError(
            f"archive contains {members} entries; the limit is {limits.max_members}"
        )
    if expanded_bytes > limits.max_uncompressed_bytes:
        raise ArchiveError(
            f"archive expands to {expanded_bytes} bytes; the limit is "
            f"{limits.max_uncompressed_bytes}"
        )
    compressed_bytes = max(archive.stat().st_size, 1)
    if expanded_bytes > compressed_bytes * limits.max_compression_ratio:
        raise ArchiveError(
            "archive expansion ratio is too high; refusing a possible archive bomb"
        )


def _extract_zip(archive: Path, dest: Path, limits: ArchiveLimits) -> None:
    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        # Validate every member before writing anything, so a hostile archive
        # cannot leave a half-extracted tree behind.
        for info in members:
            _check_zip_member(info, dest)
        _check_resource_limits(
            archive,
            members=len(members),
            expanded_bytes=sum(info.file_size for info in members if not info.is_dir()),
            limits=limits,
        )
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


def extract(
    archive: Path, dest: Path, *, limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS
) -> None:
    """Unpack ``archive`` into ``dest``, refusing anything but files and dirs."""
    if tarfile.is_tarfile(archive):
        try:
            with tarfile.open(archive) as tar:
                members = tar.getmembers()
                for member in members:
                    if not (member.isfile() or member.isdir()):
                        raise ArchiveError(
                            f"refusing to extract {member.name!r}: only regular files "
                            "and directories are allowed in a pack"
                        )
                    if member.size < 0:
                        raise ArchiveError(
                            f"refusing to extract {member.name!r}: invalid member size"
                        )
                _check_resource_limits(
                    archive,
                    members=len(members),
                    expanded_bytes=sum(m.size for m in members if m.isfile()),
                    limits=limits,
                )
                # Python 3.12 'data' filter blocks path traversal, absolute
                # paths, device/special files, and unsafe links.
                tar.extractall(dest, members=members, filter="data")
        except tarfile.TarError as exc:
            # Surface a rejected member as an ArchiveError like the zip path
            # does, so an upload endpoint answers 422 rather than 500.
            raise ArchiveError(f"unsafe or corrupt tar archive: {exc}") from exc
    elif zipfile.is_zipfile(archive):
        _extract_zip(archive, dest, limits)
    else:
        raise ArchiveError(f"unrecognised archive: it must be {ARCHIVE_FORMATS}")


def prune_mac_cruft(root: Path) -> None:
    for path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.name not in _MAC_CRUFT and not path.name.startswith("._"):
            continue
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


def module_present(root: Path, module: str) -> bool:
    """Would ``import <module>`` resolve with ``root`` on sys.path?"""
    importlib.invalidate_caches()
    return importlib.machinery.PathFinder().find_spec(module, [str(root)]) is not None


def flatten_single_wrapper(dest: Path, looks_right: Callable[[Path], bool]) -> bool:
    """Lift a lone wrapper directory's contents up to the pack root.

    ``tar -czf pack.tar.gz my-build/`` nests everything one level too deep, and
    both consumers put the pack root itself where the nesting matters — on
    `sys.path` for an ML pack, and as the module package directory for a module
    pack. Without this the pack installs "successfully" and is then invisible.

    ``looks_right`` is the caller's own test for "this is the level the pack
    actually starts at", so a wrapper is only lifted when doing so fixes
    something.
    """
    entries = list(dest.iterdir())
    if len(entries) != 1 or not entries[0].is_dir():
        return False
    wrapper = entries[0]
    if not looks_right(wrapper):
        return False
    for child in list(wrapper.iterdir()):
        shutil.move(str(child), str(dest / child.name))
    wrapper.rmdir()
    return True


def install_archive(
    archive: Path,
    dest: Path,
    *,
    sha256: str = "",
    validate: Callable[[Path], None] | None = None,
    limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS,
) -> None:
    """Verify, extract and validate into staging, then swap into ``dest``.

    ``sha256`` empty means "no pinned checksum" — which is a decision the
    CALLER makes and must not make for a URL. Both consumers refuse an
    unpinned URL install before they ever get here; the unpinned allowance is
    local-file only, for an archive an admin hand-delivered.

    ``validate`` is handed the staging directory and raises if the layout is
    wrong. It runs before anything existing is touched, which is the whole
    point of the staging step: a rejection at layout-verification time is
    exactly as harmless as a rejection at extraction time.
    """
    if sha256:
        digest = sha256_of(archive)
        if digest != sha256:
            raise IntegrityError(
                f"checksum mismatch: expected {sha256[:12]}…, got {digest[:12]}…"
            )

    staging = dest.with_name(dest.name + STAGING_SUFFIX)
    shutil.rmtree(staging, ignore_errors=True)
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.mkdir(parents=True)
    try:
        extract(archive, staging, limits=limits)
        prune_mac_cruft(staging)
        if validate is not None:
            validate(staging)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    # Only now is the existing install touched. The window between these two
    # lines is the only moment a pack is absent, and nothing can fail in it.
    previous = dest.with_name(dest.name + PREVIOUS_SUFFIX)
    shutil.rmtree(previous, ignore_errors=True)
    if dest.exists():
        dest.rename(previous)
    try:
        staging.rename(dest)
    except Exception:
        # A filesystem error during the final rename must not turn a failed
        # upgrade into an uninstall. Restore the known-good tree first.
        if previous.exists() and not dest.exists():
            previous.rename(dest)
        raise
    shutil.rmtree(previous, ignore_errors=True)
