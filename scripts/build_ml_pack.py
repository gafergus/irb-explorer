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
import ssl
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CATALOG_FILE = REPO_ROOT / "corpus" / "ml_packs.yaml"
DEFAULT_OUT = REPO_ROOT / "dist" / "ml-packs"
GITHUB_REPO = "gafergus/irb-explorer"

# Pip artefacts that exist only to bootstrap the staging venv.
_EXCLUDE = {"pip", "setuptools", "wheel", "pkg_resources", "_distutils_hack", "distutils-precedence.pth"}


@dataclass(frozen=True)
class ModelFile:
    """One weight file fetched into the pack at a fixed path.

    Model weights are not pip packages, so they cannot come from the staging
    venv. They are downloaded straight into the staging tree at ``dest``,
    which is the path the runtime looks for — ``feedback/transcribe.py`` and
    ``kb/embed.py`` both pass an explicit local path and never a model name,
    because a bare name makes the library reach for the network at runtime and
    that must never happen inside the app.

    ``url`` MUST pin an immutable revision, not a branch. A tag or ``main``
    would make the archive's sha256 change under us, and the whole point of
    :func:`_write_tarball` being byte-reproducible is that the same inputs
    yield the same checksum — which is what the in-app Download button
    verifies against.
    """

    url: str
    dest: str
    #: Optional pin, verified after download. Filled in once a build has been
    #: run and the digest is known; until then the build prints what it got.
    sha256: str = ""


@dataclass(frozen=True)
class Recipe:
    """How to populate the staging environment for one pack id."""

    # Installed first, from their own index (keeps the ~4 GB CUDA stack out).
    preinstall: list[str] = field(default_factory=list)
    preinstall_index: str = ""
    requirements: list[str] = field(default_factory=list)
    #: Version bounds applied to EVERY pip call in the build.
    #:
    #: A pin in ``preinstall`` does not survive: the requirements install is a
    #: separate `pip install`, it re-resolves, and it will happily upgrade what
    #: the first call pinned. The Intel docling pack was built exactly once
    #: that way and shipped NumPy 2.5.2 alongside torch 2.2.2 — 308 MB that
    #: imported cleanly and could not parse a page. Constraints are the pip
    #: mechanism that holds across invocations; use this, not ``preinstall``,
    #: whenever a bound must survive the whole build.
    constraints: list[str] = field(default_factory=list)
    #: Weight files fetched into the staging tree after pip is done.
    models: list[ModelFile] = field(default_factory=list)


def _recipe(pack_id: str, version: str, target: str) -> Recipe:
    if pack_id == "docling-parser":
        if target == "darwin-x86_64":
            # PyTorch published its last macOS x86_64 build as 2.2.2 — there is
            # no newer Intel-Mac wheel on any index, so the Intel pack pins it.
            # macOS torch wheels are CPU-only regardless, so no special index.
            #
            # `numpy<2` is NOT belt-and-braces. torch 2.2.2 was compiled
            # against NumPy 1.x; with the NumPy 2.5.x the resolver picks by
            # default, torch still imports and simple tensor maths still runs,
            # so a smoke test that only imports it passes. What actually
            # breaks is the bridge: `torch.from_numpy` and `Tensor.numpy()`
            # both raise "Numpy is not available", and docling then fails
            # every page with "Unable to create tensor". A pack that imports
            # cleanly and parses nothing is the worst possible artifact, so
            # the pin is load-bearing.
            #
            # `docling-parse` is pinned rather than left to the resolver
            # because docling 2.73.1 asks for `>=4.7.0,<5.0.0` and only
            # 4.6.0–4.7.2 publish Intel wheels — the range is wider than the
            # set that can actually install here.
            return Recipe(
                preinstall=["torch==2.2.2", "torchvision==0.17.2"],
                requirements=[f"docling=={version}", "docling-parse==4.7.2"],
                # In `constraints`, NOT `preinstall`. Pinning numpy in the
                # preinstall step is what the first build of this pack did,
                # and docling's install re-resolved it straight back up to
                # 2.5.2. Measured on the artifact, not guessed.
                constraints=["numpy<2"],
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
    if pack_id == "whisper-small-en":
        # faster-whisper is pure Python over ctranslate2; both publish macOS
        # wheels for arm64 AND x86_64 and pull no torch, which is why dictation
        # is not an Intel-Mac casualty the way docling is.
        #
        # Weights come from Systran, who maintain the reference faster-whisper
        # conversions. Several third-party "-int8" repos exist and are smaller,
        # but they are individual accounts with no provenance; pinning one into
        # a regulatory tool to save bandwidth is a bad trade. The on-disk model
        # is float16 and `transcribe.py` opens it with compute_type="int8", so
        # inference is int8 either way — the quantization happens on load.
        rev = "d1d751a5f8271d482d14ca55d9e2deeebbae577f"
        base = f"https://huggingface.co/Systran/faster-whisper-small.en/resolve/{rev}"
        return Recipe(
            requirements=["faster-whisper==1.1.0"],
            # Exactly the four files CTranslate2 opens. `transcribe.py` passes
            # models/small.en as an explicit path, never a model name.
            models=[
                ModelFile(f"{base}/{f}", f"models/small.en/{f}", d)
                for f, d in {
                    "config.json": "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae",
                    "model.bin": "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a",
                    "tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
                    "vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
                }.items()
            ],
        )
    if pack_id == "embed-bge-small":
        # onnxruntime + tokenizers, no torch — see the catalog note.
        #
        # The quantized ONNX export comes from Xenova, whose conversions are
        # what transformers.js ships against, so they are widely exercised.
        # BAAI publishes only an fp32 export (126 MB against 32 MB), and the
        # catalog advertises int8; taking the fp32 would quadruple a download
        # for a retrieval model whose recall difference is not measurable at
        # this size. The tokenizer is taken from BAAI, the model's own repo.
        xen = "ea104dacec62c0de699686887e3f920caeb4f3e3"
        baai = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
        dest = "models/bge-small-en-v1.5"
        return Recipe(
            requirements=["onnxruntime>=1.17,<2", "tokenizers>=0.15,<1"],
            models=[
                ModelFile(
                    f"https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/{xen}/onnx/model_quantized.onnx",
                    f"{dest}/model.onnx",
                    "6c9c6101a956d62dfb5e7190c538226c0c5bb9cb27b651234b6df063ee7dbfe4",
                ),
                ModelFile(
                    f"https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/{baai}/tokenizer.json",
                    f"{dest}/tokenizer.json",
                    "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
                ),
            ],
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
        _run([*pip, "install", "--quiet", "--upgrade", "pip==26.2"])
        # One constraints file, passed to every install below, so a bound set
        # for the first call cannot be re-resolved away by the second.
        cons: list[str] = []
        if recipe.constraints:
            cfile = Path(tmp) / "constraints.txt"
            cfile.write_text("\n".join(recipe.constraints) + "\n")
            cons = ["-c", str(cfile)]
        if recipe.preinstall:
            index = ["--index-url", recipe.preinstall_index] if recipe.preinstall_index else []
            _run([*pip, "install", *index, *cons, *recipe.preinstall])
        if recipe.requirements:
            _run([*pip, "install", *cons, *recipe.requirements])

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


def _ssl_context() -> ssl.SSLContext:
    """A verifying SSL context that works on a framework Python.

    python.org builds ship without a usable system CA bundle unless someone
    has run "Install Certificates.command", so urllib fails with
    CERTIFICATE_VERIFY_FAILED while pip and curl are fine — pip carries its
    own bundle and curl uses the system store. Using certifi (already present
    transitively) makes this script work on a clean machine.

    Verification is never disabled: these downloads become the weights an
    analyst's dictation and knowledge base run on.
    """
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _fetch_models(recipe: Recipe, staging: Path) -> None:
    """Download the pack's weight files into the staging tree.

    Streams to disk — the Whisper model is ~460 MB and does not belong in
    memory. Verifies any pinned sha256 and prints the digest either way, so
    the first build of a new recipe tells you what to pin.
    """
    for model in recipe.models:
        dest = staging / model.dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"  fetching {model.dest} …", flush=True)
        digest = hashlib.sha256()
        with urllib.request.urlopen(model.url, timeout=120, context=_ssl_context()) as response:
            with open(dest, "wb") as fh:
                while chunk := response.read(1 << 20):
                    digest.update(chunk)
                    fh.write(chunk)
        got = digest.hexdigest()
        size_mb = dest.stat().st_size / (1024 * 1024)
        if model.sha256 and got != model.sha256:
            raise SystemExit(
                f"checksum mismatch for {model.dest}\n"
                f"  expected {model.sha256}\n  got      {got}\n"
                "The upstream file changed under a pinned revision, which "
                "should be impossible — do not ship this pack."
            )
        pinned = "verified" if model.sha256 else f"UNPINNED sha256 {got}"
        print(f"    {size_mb:.0f} MB  {pinned}")


def _verify_models(recipe: Recipe, staging: Path) -> None:
    """Every declared weight file must exist and be non-empty.

    Cheap, and it catches the failure mode this project keeps hitting: an
    artifact that installs cleanly and then dies at runtime on a missing file.
    """
    for model in recipe.models:
        path = staging / model.dest
        if not path.is_file() or path.stat().st_size == 0:
            raise SystemExit(
                f"{model.dest} is missing or empty in the staged pack — it "
                "would install and then fail on first use"
            )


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
        recipe = _recipe(args.pack, version, target)
        _stage(recipe, staging, target)
        _fetch_models(recipe, staging)
        _verify_models(recipe, staging)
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
