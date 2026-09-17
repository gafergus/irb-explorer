"""Install / remove ML packs from an external URL or a local archive file.

An install: (optionally) verify the archive's SHA-256 against the catalog,
safe-extract it into a version-scoped dir, normalise the layout, verify the
pack's ``import_check`` module actually resolves, and only then write a
``.complete`` sentinel. Nothing is considered installed without that sentinel,
and no unverified code is ever extracted when a checksum is pinned.

Both tar (``.tar.gz`` / ``.tgz`` / ``.tar``) and zip archives are accepted —
an admin building a pack by hand reaches for whichever archiver is closest,
and Finder's right-click → Compress produces a zip.

**The archive machinery itself now lives in `src/archives.py`**, because
module packs (`modules/pack.py`) need exactly the same guarantees and a second
implementation of "is this archive safe" is how the second one ends up being
the loose one. What stayed here is what is actually about ML packs: the
progress hook, the `.complete` sentinel, the `error.txt` a card reads, and the
`import_check` layout rule. `PackError` and `PackIntegrityError` are aliases
for the shared exceptions rather than subclasses — a subclass would not be
raised by the shared code, so every `except PackError` in the product would
have quietly stopped catching anything.
"""

from __future__ import annotations

import shutil
import tempfile
import urllib.request
from pathlib import Path

from archives import (
    ML_PACK_LIMITS,
    ArchiveError,
    IntegrityError,
    flatten_single_wrapper,
    install_archive,
    module_present,
)
from mlpacks.catalog import load_catalog
from mlpacks.models import PackSpec, PackState
from mlpacks.paths import complete_marker, error_file, pack_dir, pack_id_dir, progress_file

# Pack ids whose install is running in this process (BackgroundTask).
_IN_PROGRESS: set[str] = set()

#: The shared archive errors, under the names this module has always used.
#: Aliases, not subclasses: `archives.install_archive` raises the shared
#: classes, and a subclass here would mean `except PackError` — in
#: `api/admin/mlpacks.py` and in the tests — silently caught nothing.
PackError = ArchiveError
PackIntegrityError = IntegrityError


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


def _verify_layout(spec: PackSpec, dest: Path) -> None:
    """Fail the install now if the pack could never import, rather than at use."""
    if not spec.import_check:
        return
    if module_present(dest, spec.import_check):
        return
    if flatten_single_wrapper(dest, lambda d: module_present(d, spec.import_check)):
        return
    found = sorted(p.name for p in dest.iterdir())[:10] or ["(empty)"]
    raise PackError(
        f"{spec.id}: the archive does not provide {spec.import_check!r} at its root. "
        f"Found: {', '.join(found)}. A pack must be an archive of the *contents* of "
        f"a site-packages-style directory, so that {spec.import_check!r} sits at the "
        "top level."
    )


def _install_archive(spec: PackSpec, archive: Path) -> None:
    """Verify + extract + validate into staging, then swap — see `archives.py`.

    The old order was destroy-then-extract, which meant any rejection -- a
    checksum mismatch, an unrecognised archive, a wrong layout -- destroyed a
    working install. An admin who fed the Components tab the wrong file lost a
    working embedding pack and was left with an `error.txt`. That ordering now
    belongs to `archives.install_archive`, shared with module packs; what is
    still this module's own is the `import_check` layout rule handed to it and
    the `.complete` sentinel written after it returns.
    """
    install_archive(
        archive,
        pack_dir(spec),
        sha256=spec.sha256,
        validate=lambda staging: _verify_layout(spec, staging),
        limits=ML_PACK_LIMITS,
    )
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
