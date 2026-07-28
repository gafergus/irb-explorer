#!/usr/bin/env python3
"""Build a distributable ML pack archive from a catalog entry.

A "pack" is a relocatable site-packages-style tree, archived so that its
importable top level sits at the archive root — that is exactly what
``mlpacks.store`` extracts and ``mlpacks.activate`` puts on ``sys.path``.

    make build-ml-pack PACK=docling-parser
    make publish-ml-pack PACK=docling-parser TAG=ml-packs-v1

Packs carrying native wheels are built for the machine you run this on, and
pinned into the catalog entry whose ``platform`` matches. Build the Intel pack
on an Intel Mac (or under ``arch -x86_64``), same as the app itself.

The tarball is byte-reproducible (sorted members, zeroed mtime/uid/gid, gzip
header without a timestamp) so the same inputs always yield the same sha256.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.machinery
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CATALOG_FILE = REPO_ROOT / "corpus" / "ml_packs.yaml"
DEFAULT_OUT = REPO_ROOT / "dist" / "ml-packs"
GITHUB_REPO = "gafergus/irb-explorer"

# Pip artefacts that exist only to bootstrap the staging venv.
_EXCLUDE = {"pip", "setuptools", "wheel", "pkg_resources", "_distutils_hack", "distutils-precedence.pth"}


@dataclass
class Recipe:
    """How to populate the staging environment for one pack id."""

    # Installed first, from their own index (keeps the ~4 GB CUDA stack out).
    preinstall: list[str] = field(default_factory=list)
    preinstall_index: str = ""
    requirements: list[str] = field(default_factory=list)


def _recipe(pack_id: str, version: str, target: str) -> Recipe:
    if pack_id == "docling-parser":
        if target == "darwin-x86_64":
            # PyTorch published its last macOS x86_64 build as 2.2.2 — there is
            # no newer Intel-Mac wheel on any index, so the Intel pack pins it.
            # macOS torch wheels are CPU-only regardless, so no special index.
            return Recipe(
                preinstall=["torch==2.2.2", "torchvision==0.17.2"],
                requirements=[f"docling=={version}"],
            )
        # Same trick as the Dockerfile: satisfy docling's transitive `torch`
        # from the CPU-only index before docling itself resolves.
        return Recipe(
            preinstall=["torch", "torchvision"],
            preinstall_index="https://download.pytorch.org/whl/cpu",
            requirements=[f"docling=={version}"],
        )
    if pack_id == "spacy-en-lg":
        # The model is published as a wheel on the spacy-models releases page.
        # spacy itself already ships in the app bundle — only the model data
        # belongs in the pack.
        return Recipe(
            requirements=[
                "https://github.com/explosion/spacy-models/releases/download/"
                f"en_core_web_lg-{version}/en_core_web_lg-{version}-py3-none-any.whl"
            ]
        )
    raise SystemExit(
        f"no build recipe for pack {pack_id!r} — add one to scripts/build_ml_pack.py"
    )


def _platform_token() -> str:
    return f"{sys.platform}-{platform.machine()}"


# A universal2 python — run under Rosetta it builds a genuine x86_64 env and
# therefore pulls Intel wheels. Same mechanism as scripts/build_intel_app.sh.
X86_PYTHON = "/usr/local/bin/python3.12"


def _cross_prefix(target: str) -> list[str]:
    """Command prefix that makes pip resolve wheels for ``target``."""
    if target == _platform_token():
        return []
    if target == "darwin-x86_64" and sys.platform == "darwin":
        if subprocess.run(["arch", "-x86_64", "/usr/bin/true"], check=False).returncode != 0:
            raise SystemExit("Rosetta 2 is required to build the Intel pack: softwareupdate --install-rosetta")
        if not Path(X86_PYTHON).exists():
            raise SystemExit(f"no universal2 python at {X86_PYTHON} (set X86_PYTHON)")
        return ["arch", "-x86_64"]
    raise SystemExit(f"cannot build a {target} pack on {_platform_token()} — run the build on that platform")


def _load_specs() -> list[dict]:
    import yaml

    raw = yaml.safe_load(CATALOG_FILE.read_text()) or {}
    return list(raw.get("packs") or [])


def _resolve_spec(pack_id: str, target: str | None = None) -> dict:
    token = target or _platform_token()
    matches = [s for s in _load_specs() if s["id"] == pack_id]
    if not matches:
        known = sorted({s["id"] for s in _load_specs()})
        raise SystemExit(f"unknown pack {pack_id!r}; catalog has: {', '.join(known)}")
    for spec in matches:
        if spec.get("platform") in (token, "any"):
            return spec
    plats = ", ".join(str(s.get("platform")) for s in matches)
    raise SystemExit(
        f"{pack_id} has no catalog entry for this machine ({token}); entries exist for: {plats}"
    )


def _run(cmd: list[str]) -> None:
    print(f"  $ {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True)


def _stage(recipe: Recipe, staging: Path, target: str) -> None:
    """Resolve the pack's dependency tree in a throwaway venv, then harvest it."""
    prefix = _cross_prefix(target)
    interpreter = X86_PYTHON if prefix else sys.executable
    with tempfile.TemporaryDirectory(prefix="mlpack-venv-") as tmp:
        venv = Path(tmp) / "venv"
        _run([*prefix, interpreter, "-m", "venv", str(venv)])
        pip = [*prefix, str(venv / "bin" / "python"), "-m", "pip"]
        if prefix:
            got = subprocess.run(
                [*prefix, str(venv / "bin" / "python"), "-c", "import platform;print(platform.machine())"],
                check=True, capture_output=True, text=True,
            ).stdout.strip()
            if f"{sys.platform}-{got}" != target:
                raise SystemExit(f"staging venv reports {got}, expected {target} — Rosetta build is not taking")
        _run([*pip, "install", "--quiet", "--upgrade", "pip"])
        if recipe.preinstall:
            index = ["--index-url", recipe.preinstall_index] if recipe.preinstall_index else []
            _run([*pip, "install", *index, *recipe.preinstall])
        if recipe.requirements:
            _run([*pip, "install", *recipe.requirements])

        site = next(venv.glob("lib/python*/site-packages"))
        staging.mkdir(parents=True, exist_ok=True)
        for entry in sorted(site.iterdir()):
            stem = entry.name.split("-")[0]
            if entry.name in _EXCLUDE or stem in _EXCLUDE:
                continue
            if entry.name == "__pycache__":
                continue
            dest = staging / entry.name
            if entry.is_dir():
                shutil.copytree(entry, dest, symlinks=True)
            else:
                shutil.copy2(entry, dest, follow_symlinks=False)

    # Bytecode is regenerated on first import and only bloats the download.
    for cache in staging.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def _verify_import(staging: Path, module: str) -> None:
    importlib.invalidate_caches()
    if importlib.machinery.PathFinder().find_spec(module, [str(staging)]) is None:
        found = ", ".join(sorted(p.name for p in staging.iterdir())[:10])
        raise SystemExit(
            f"staged tree does not provide {module!r} at its root (found: {found}). "
            "The recipe is wrong — the pack would install and then fail to import."
        )


def _write_tarball(staging: Path, out: Path) -> None:
    """Reproducible .tar.gz of the *contents* of staging (no wrapper dir)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    paths = sorted(staging.rglob("*"), key=lambda p: str(p.relative_to(staging)))
    with open(out, "wb") as raw:
        # filename="" keeps the output path out of the gzip FNAME header —
        # otherwise the same tree yields a different sha256 per output name.
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
                for path in paths:
                    info = tar.gettarinfo(str(path), arcname=str(path.relative_to(staging)))
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    info.mtime = 0
                    if info.isreg():
                        with open(path, "rb") as fh:
                            tar.addfile(info, fh)
                    else:
                        tar.addfile(info)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _record_checksum(out: Path, digest: str) -> None:
    """Maintain a CHECKSUMS.txt beside the packs (same convention as fixtures/).

    Packs are distributed alongside the .dmg rather than downloaded, so this is
    how a recipient verifies the archive they were handed.
    """
    manifest = out.parent / "CHECKSUMS.txt"
    lines = {}
    if manifest.exists():
        for line in manifest.read_text().splitlines():
            parts = line.split(maxsplit=1)
            if len(parts) == 2:
                lines[parts[1].strip()] = parts[0]
    lines[out.name] = digest
    manifest.write_text("".join(f"{d}  {n}\n" for n, d in sorted(lines.items())))
    print(f"  recorded in {manifest}")


def _pin_catalog(pack_id: str, plat: str, *, url: str, sha256: str, size_bytes: int) -> None:
    """Rewrite url/sha256/size_bytes for one entry, preserving comments."""
    text = CATALOG_FILE.read_text()
    blocks = re.split(r"(?m)^(?=  - id: )", text)
    for i, block in enumerate(blocks):
        if not re.match(rf"(?m)^  - id: {re.escape(pack_id)}\s*$", block):
            continue
        if not re.search(rf"(?m)^    platform: {re.escape(plat)}\s*$", block):
            continue
        block = re.sub(r'(?m)^(    url:).*$', f'\\1 "{url}"', block)
        block = re.sub(r'(?m)^(    sha256:).*$', f'\\1 "{sha256}"', block)
        block = re.sub(r"(?m)^(    size_bytes:).*$", f"\\1 {size_bytes}", block)
        blocks[i] = block
        CATALOG_FILE.write_text("".join(blocks))
        print(f"  pinned {pack_id} ({plat}) in {CATALOG_FILE}")
        return
    raise SystemExit(f"could not find catalog entry {pack_id} / {plat} to pin")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pack", nargs="?", help="pack id from corpus/ml_packs.yaml")
    ap.add_argument("--list", action="store_true", help="list catalog packs and exit")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"output dir (default {DEFAULT_OUT})")
    ap.add_argument(
        "--arch",
        choices=("native", "x86_64"),
        default="native",
        help="'x86_64' cross-builds the Intel pack under Rosetta on an Apple Silicon Mac",
    )
    ap.add_argument(
        "--release-tag",
        help="GitHub release tag to pin the download URL against, e.g. ml-packs-v1. "
        "Implies pinning url+sha256+size_bytes into the catalog.",
    )
    args = ap.parse_args()

    if args.list:
        for spec in _load_specs():
            print(f"{spec['id']:16} v{spec['version']:10} {spec.get('platform', 'any')}")
        return 0
    if not args.pack:
        ap.error("give a pack id (or --list)")

    target = f"{sys.platform}-x86_64" if args.arch == "x86_64" else _platform_token()
    spec = _resolve_spec(args.pack, target)
    plat = spec.get("platform", "any")
    version = str(spec["version"])
    name = f"{args.pack}-{version}-{plat}.tar.gz" if plat != "any" else f"{args.pack}-{version}.tar.gz"
    out = args.out / name

    print(f"Building {args.pack} v{version} for {plat} (running on {_platform_token()})")
    with tempfile.TemporaryDirectory(prefix="mlpack-stage-") as tmp:
        staging = Path(tmp) / "pack"
        _stage(_recipe(args.pack, version, target), staging, target)
        if spec.get("import_check"):
            _verify_import(staging, spec["import_check"])
        print("  archiving…", flush=True)
        _write_tarball(staging, out)

    size = out.stat().st_size
    digest = _sha256(out)
    print(f"\n  {out}")
    print(f"  size   {size / (1024 * 1024):.0f} MB ({size} bytes)")
    print(f"  sha256 {digest}")
    _record_checksum(out, digest)

    if args.release_tag:
        url = f"https://github.com/{GITHUB_REPO}/releases/download/{args.release_tag}/{name}"
        _pin_catalog(args.pack, plat, url=url, sha256=digest, size_bytes=size)
        print(
            f"\nNext: gh release upload {args.release_tag} {out} --clobber"
            "\n  (create the release first if it does not exist:"
            f"\n   gh release create {args.release_tag} --title 'ML packs' --notes '')"
        )
    else:
        print(
            "\nNot pinned into the catalog (no --release-tag). Install it locally via"
            "\nAdmin → Components → 'Install from file…'."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
