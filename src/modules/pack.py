"""The module install gateway. One door, and everything goes through it.

:func:`install_module_pack` is the **only** way a module's code reaches disk.
It is the fourth gateway in this codebase, and it is here for the same reason
as the other three: `llm/client.py` because the audit log depends on it,
`corpus/loader.py` because a citation must resolve against pinned text, and
`audit/log.py::record_event` because a second writer would fork the hash chain.
Here the dependency is verification. A module pack is **executable application
code with its own alembic chain**, and the way an unverified archive gets
installed is never a decision somebody makes — it is a second code path that
skipped a check the first one does.

**`tests/modules/test_install_gateway.py` is what makes that a rule rather
than a docstring**, in the shape of `test_record_event_is_the_only_writer_in_
src`: no module in `src/` outside this file may extract an archive, may drive
`archives.install_archive`, or may put a path on `sys.path`. The ML-pack
installer is the cautionary tale — it destroyed a working pack before
validating the replacement for months, and nothing failed until a customer did.

**What is verified, in order, before anything existing is touched:**

1. **Provenance of the request.** A URL install requires a pinned SHA-256 in
   the catalog and is refused here, not at the caller — a caller is a place a
   second caller gets added next to. The unpinned allowance is local-file only,
   for an archive an administrator carried to the machine themselves.
2. **The checksum**, whenever the catalog pins one — *including* on a
   hand-delivered file, and *including* on a reinstall or an upgrade of a
   version already installed. Nothing is trusted from a previous install and
   nothing is skipped because a version string matched: the archive in front of
   us is the thing being verified, every time.
3. **The archive format**, and that every member is a regular file or a
   directory landing inside the destination (`archives.extract`).
4. **The layout** (:func:`verify_module_layout`) — a package root, and version
   scripts unaccompanied by an alembic environment of their own.

Only then is the existing install replaced, by rename, in a window where
nothing can fail (`archives.install_archive`).

**What this does NOT protect against, written down so nobody assumes
otherwise.** A pinned SHA-256 proves the bytes are the ones the catalog named.
It does not prove the catalog is ours — anyone who can set `MODULE_CATALOG_URL`
or serve that URL can name any archive they like and pin it honestly — and it
does not make the code in the archive safe: it is imported into this process
and its migrations run against the institution's database. **Signing is the
next layer and is deliberately not in scope now.** Verified means "this is the
archive the catalog described", never "this archive is trustworthy". Until
signing exists, the trust boundary is whoever controls the catalog URL, which
is why re-pointing it is a system-administrator action.

**The pack format** (also written down in `corpus/module_catalog.yaml`, where
somebody building one will look):

    consent-0.2.0.tar.gz
    ├── __init__.py        # exposes DESCRIPTOR: modules.ModuleDescriptor
    ├── api.py
    └── migrations/        # version scripts ONLY — no env.py, no alembic.ini
        └── c001_consent_shell.py

The archive holds the CONTENTS of a package directory, and is extracted to
`registry.installed_root()/<module id>/` — the directory
`registry._load_installed` imports by file location. A single wrapping
directory is lifted, so `tar -czf pack.tgz consent/` works as well.

**Installing is not enabling.** This module writes code to disk and stops. The
ordering that matters — install → migrate → *then* flip entitlement — belongs
to `activation.activate`, and `api/admin/modules.py` calls this and then that,
in that order, so a failed migration leaves the module off rather than the app
broken.
"""

from __future__ import annotations

import shutil
import tempfile
import urllib.request
from pathlib import Path
from typing import BinaryIO

from archives import (
    MODULE_PACK_LIMITS,
    ArchiveError,
    flatten_single_wrapper,
    install_archive,
)
from modules.catalog import ModulePackSpec
from modules.registry import installed_root

#: Files a pack's `migrations/` directory must not contain. A pack ships
#: version scripts and nothing else: an `env.py` inside a pack is a way to
#: reach the CORE chain — `modules/migrate.py` hands the module's env a live
#: connection, and a pack's own env could stamp `alembic_version` with whatever
#: it liked. `tests/modules/test_structural_rails.py` asserts this for the
#: bundled modules by reading the source; this asserts it for the ones that
#: arrive at runtime, where no reviewer is watching.
FORBIDDEN_MIGRATION_FILES = ("env.py", "alembic.ini")

#: How much of a download we will write to disk before giving up. A module pack
#: is source code — Consent's is kilobytes — and this is three orders of
#: magnitude of headroom above that.
#:
#: The cap exists because the checksum cannot help here: it is computed from a
#: file that has already been written, so a URL that streams forever fills the
#: disk BEFORE anything gets to verify it, and the machine it fills is the one
#: running the institution's reviews. `catalog.MAX_CATALOG_BYTES` is the same
#: guard one layer up, for the same reason.
#: **Sized against what actually has to fit, and it must stay that way.** The
#: first value here was 256 MiB, chosen without measuring, and it rejected both
#: docling packs with a 422 -- 281 MB on Apple Silicon, 341 MB on Intel -- so
#: the parser add-on could not be installed on any machine. The real packs
#: today top out at whisper-small-en (x86_64) at 497 MB, with spacy-en-lg at
#: 382 MB behind it. 1 GiB leaves room for a pack to roughly double without
#: another outage, while still refusing a stream that means to fill the disk.
#:
#: Before lowering this, measure the packs: `scripts/build_ml_pack.py --list`
#: names them, and the artefacts are what they weigh.
MAX_PACK_BYTES = 1024 * 1024 * 1024


def pack_dir(module_id: str) -> Path:
    """Where this module's installed code lives. Named for the module id
    because `registry._load_installed` refuses a pack whose `DESCRIPTOR.id`
    disagrees with its directory name."""
    return installed_root() / module_id


def is_pack_installed(module_id: str) -> bool:
    """Whether a pack directory is on disk for this module.

    Not the same question as "is this module's code present" — a bundled
    module's code is in the release and answers False here. `registry.discover`
    is the question about presence; this one is about whether there is anything
    for `remove_pack` to delete.
    """
    return (pack_dir(module_id) / "__init__.py").is_file()


def remove_pack(module_id: str) -> bool:
    """Delete an installed pack's directory. Returns whether one was there.

    Removes CODE only. Module tables are never dropped — see
    `modules/activation.py`; retention governs how long data is kept, and a
    module reinstalled later must find its records where it left them.
    """
    directory = pack_dir(module_id)
    existed = directory.is_dir()
    shutil.rmtree(directory, ignore_errors=True)
    return existed


def verify_module_layout(staging: Path) -> None:
    """Refuse an archive that is not a module package, before anything is
    replaced. Raises `ArchiveError`, which the API turns into a 422."""
    if not (staging / "__init__.py").is_file():
        lifted = flatten_single_wrapper(staging, lambda d: (d / "__init__.py").is_file())
        if not lifted:
            found = sorted(p.name for p in staging.iterdir())[:10] or ["(empty)"]
            raise ArchiveError(
                "this archive is not a module pack: it has no '__init__.py' at "
                f"its root. Found: {', '.join(found)}. A module pack is an "
                "archive of the CONTENTS of the module's package directory."
            )
    migrations = staging / "migrations"
    if migrations.is_dir():
        for name in FORBIDDEN_MIGRATION_FILES:
            if (migrations / name).exists():
                raise ArchiveError(
                    f"refusing this pack: its migrations/ directory contains "
                    f"{name!r}. A module pack ships alembic VERSION SCRIPTS "
                    "only — the environment they run under is the host's, and a "
                    "pack that brought its own could write the core chain's "
                    "version table."
                )


def _download(spec: ModulePackSpec) -> Path:
    """Fetch the catalog's URL to a temp file. Refuses without a pinned hash.

    The refusal lives here rather than at a caller because a caller is a place
    a second caller gets added beside — and the second one is the one that
    forgets. Nothing has been written to the modules directory at this point,
    and nothing will be until the checksum matches.
    """
    if not spec.url:
        raise ArchiveError(f"{spec.id}: the catalog gives no download URL for this module")
    if not spec.sha256:
        raise ArchiveError(
            f"{spec.id}: a module is executable code, so a URL install requires a "
            "pinned sha256 in the catalog. Use 'Install from file' for an archive "
            "you obtained and trust yourself."
        )
    with tempfile.NamedTemporaryFile(delete=False, suffix=".tar.gz") as tmp:
        destination = Path(tmp.name)
    try:
        _fetch_capped(spec.url, destination)
    except BaseException:
        # Including the cap's own refusal: a partial download is not a pack,
        # and leaving it in the temp dir is how a refused install still costs
        # the disk it was refused for taking.
        destination.unlink(missing_ok=True)
        raise
    return destination


def write_capped(source: BinaryIO, destination: BinaryIO) -> None:
    """Copy ``source`` into ``destination``, refusing past :data:`MAX_PACK_BYTES`.

    The upload half of :func:`_fetch_capped`, and it exists for the reason
    that function's docstring gives: a checksum is computed from a file that
    has already been written, so it cannot help against bytes that fill the
    disk on the way in — and the disk they fill is the one running the
    institution's reviews.

    That reasoning applies MORE to an upload than to a download, not less.
    `POST /modules/{id}/install-file` is the one door where an unpinned
    archive is allowed at all, so it is the less-verified of the two.

    **The spool is now capped too, and not here — it cannot be.** `UploadFile`
    writes the whole request body to a temp file before a route body ever runs,
    so this function, which is a route body, was never in a position to stop
    it: it prevented the second copy and the install while the first copy had
    already filled the disk. That half is closed by
    `api/body_limit.py::BodySizeLimitMiddleware`, which counts the body as it
    arrives and refuses at the transport. This cap stays, deliberately, and
    stays the TIGHTER of the two — the transport cap allows an envelope's worth
    more, so an oversized pack still gets the readable 422 below rather than a
    bare 413 from a layer that knows nothing about packs.

    Raises `ArchiveError`, which both callers turn into a 422 — the same
    answer a bad archive gets, because from the administrator's side this is
    one: the file they chose is not something this install will take.
    """
    written = 0
    for chunk in iter(lambda: source.read(1 << 20), b""):
        written += len(chunk)
        if written > MAX_PACK_BYTES:
            raise ArchiveError(
                f"refusing this upload: it is larger than {MAX_PACK_BYTES} "
                "bytes, and a module pack is source code. Nothing was "
                "installed."
            )
        destination.write(chunk)


def _fetch_capped(url: str, destination: Path) -> None:
    """Stream ``url`` to ``destination``, refusing past :data:`MAX_PACK_BYTES`.

    Streamed rather than `urlretrieve`d so the cap is enforced as the bytes
    arrive. A `Content-Length` header is not the check — a hostile server is
    free to understate it, and the number that matters is what was written.
    """
    written = 0
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310
        with open(destination, "wb") as out:
            for chunk in iter(lambda: response.read(1 << 20), b""):
                written += len(chunk)
                if written > MAX_PACK_BYTES:
                    raise ArchiveError(
                        f"refusing this download: it is larger than "
                        f"{MAX_PACK_BYTES} bytes, and a module pack is source "
                        "code. Nothing was installed."
                    )
                out.write(chunk)


def install_module_pack(spec: ModulePackSpec, *, archive: Path | None = None) -> None:
    """Put ``spec``'s code on disk, having verified it. The only way in.

    ``archive`` names a file an administrator already has — the offline path,
    and the one place an unpinned pack is allowed, because somebody carried it
    here and there is no network in it to intercept. Omit it and the pack is
    downloaded from the catalog, which requires a pinned checksum.

    Either way the SAME verification runs on the SAME bytes: `spec.sha256` is
    handed to `archives.install_archive` unconditionally, so a hand-delivered
    archive that disagrees with a published checksum is refused too, and a
    reinstall or an upgrade re-verifies rather than trusting what a previous
    install concluded.
    """
    downloaded = None if archive is not None else _download(spec)
    source = archive if archive is not None else downloaded
    assert source is not None
    try:
        install_archive(
            source,
            pack_dir(spec.id),
            sha256=spec.sha256,
            validate=verify_module_layout,
            limits=MODULE_PACK_LIMITS,
        )
    finally:
        if downloaded is not None and downloaded.exists():
            downloaded.unlink(missing_ok=True)
