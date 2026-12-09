# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the VIA standalone macOS .app (Phase-0 POC).

Excludes the heavy torch/Docling parse stack (~800 MB) — parsing is lazy and
gets replaced by the lightweight parser in the slimming phase — while keeping
Presidio + spaCy (de-identification) and the FastAPI app. Bundles the runtime
data trees so `resource_root()` (== sys._MEIPASS when frozen) finds them.
"""
import os
import subprocess
import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules

#: Marketing version. Changes when the product does.
VERSION = "0.3.0"


def _build_version() -> str:
    """``0.3.0+<sha>``, or ``0.3.0`` outside a git checkout.

    Every build reported a bare ``0.3.0``, so "which build is this?" could not
    be answered from the bundle at all. On 2026-09-13 that cost several rounds
    of support across two machines: the only way to tell a current install from
    a stale one was to look for a migration file by name and count it.

    A dirty tree is marked, because a bundle built from uncommitted work is not
    the commit it claims and is exactly the kind that gets shipped by accident.
    """
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
    except Exception:
        return VERSION
    if not sha:
        return VERSION
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        capture_output=True, text=True, timeout=5,
    ).stdout.strip()
    return f"{VERSION}+{sha}{'.dirty' if dirty else ''}"


BUILD_VERSION = _build_version()

# Put this repo's flat `src/` on sys.path BEFORE any collect_* call.
#
# `collect_submodules` walks a package by IMPORTING it, using the live
# sys.path at spec-evaluation time — not `pathex`, which only affects
# PyInstaller's own analysis. With a flat `src/` layout and no PYTHONPATH,
# every first-party package here is unimportable, and collect_submodules
# returns [] rather than raising. The build then succeeds, signs, notarizes,
# and ships an app missing every dynamically-imported module.
#
# That is not hypothetical: it shipped. `llm/prompts/check_shared.py` imports
# its eleven check modules via importlib, so static analysis cannot see them
# and collect_submodules was their only route into the bundle. The .app died
# on launch with `No module named 'llm.prompts.check_risks_minimized'`.
#
# Doing it here rather than exporting PYTHONPATH in the build scripts is
# deliberate: there are two of them (arm64 and Intel), plus anyone running
# `pyinstaller` by hand. The spec knows where it lives; fix it once.
# NB: PyInstaller's SPECPATH is the DIRECTORY containing the spec, not the
# spec file — no dirname().
_SRC = os.path.join(os.path.abspath(SPECPATH), "src")  # noqa: F821 - PyInstaller global
if not os.path.isdir(_SRC):
    raise SystemExit(f"[spec] FATAL: no src/ directory at {_SRC!r}")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

# Which CPU architecture to freeze. Unset → PyInstaller uses the running
# interpreter's native arch (arm64 on Apple Silicon). Set IRB_TARGET_ARCH=x86_64
# (and run under an x86_64 interpreter — see scripts/build_intel_app.sh) to build
# the Intel bundle. Passing an explicit target_arch also makes PyInstaller fail
# loudly if a wrong-arch binary is collected, instead of shipping a broken app.
_TARGET_ARCH = os.environ.get("IRB_TARGET_ARCH") or None

def _tldextract_snapshot():
    """tldextract's bundled public-suffix list, which the frozen app MUST carry.

    `deidentify/presidio_pass.py` runs tldextract offline -- no network fetch
    of the suffix list, which is right for a product that promises PHI never
    leaves the machine -- so the only list it can read is the `.tld_set_snapshot`
    shipped inside the package. It is a dotfile, and PyInstaller collects no
    dotfile unasked. Found 2026-09-16 by walking the built bundle: every
    de-identification raised FileNotFoundError, so no document could be read
    and no review could run, while the same code passed from source. The
    smoke test now de-identifies a sentence at step 2/6 so this cannot ship
    again.
    """
    import tldextract

    pkg = os.path.dirname(tldextract.__file__)
    snap = os.path.join(pkg, ".tld_set_snapshot")
    if not os.path.exists(snap):
        raise SystemExit(f"tldextract snapshot missing at {snap}; the build must not proceed")
    return (snap, "tldextract")


datas = [
    ("corpus", "corpus"),
    ("frontend/dist", "frontend/dist"),
    ("alembic", "alembic"),
    ("alembic.ini", "."),
    ("src/web/static", "src/web/static"),
    ("src/letters/templates", "src/letters/templates"),
    # The one alembic env every module's migrations run under. alembic reads
    # env.py off the FILESYSTEM, so this cannot ride in the PYZ archive with
    # the rest of `modules/` — `modules/migrate.py` resolves it through
    # `resource_root()` and expects it here. Without this line a module pack
    # installs fine in dev and fails to migrate only inside the signed .app.
    ("src/modules/_alembic", "src/modules/_alembic"),
    # Consent's own version scripts, for the same reason one line up: alembic
    # reads them off the filesystem, `modules/consent/__init__.py` resolves
    # `MIGRATIONS_DIR` through `resource_root()`, and without this line
    # enabling Consent works in dev and fails only in the notarized build.
    # A bundled module that owns a chain needs one of these lines each.
    ("src/modules/consent/migrations", "src/modules/consent/migrations"),
    # Usage docs served by the in-app /docs viewer. Keep in step with
    # `_DOCS` in src/api/docs.py — a file listed there but not bundled here
    # silently vanishes from the viewer in the packaged app, and one bundled
    # here but not listed there is dead weight. The three SME documents were
    # removed on 2026-08-15 when that review cycle closed. DEMO.md and
    # design.md were removed on 2026-12-09: they carry SME material and are
    # local-only (gitignored), so a local copy must never be bundled.
    ("README.md", "."),
    ("DICTATION.md", "."),
]
binaries = []
hiddenimports = []

# Packages with data files / compiled extensions / dynamic imports.
#
# `en_core_web_sm` is the de-identification NLP model and MUST be bundled: with no
# model present, Presidio tries to *download* `en_core_web_lg` at runtime, which
# shells out to pip and hangs de-id forever inside the frozen app. `sm` is the
# floor (~12 MB); `lg` ships as the optional `spacy-en-lg` ML pack and is picked
# up automatically when installed (see deidentify/presidio_pass.resolve_spacy_model).
for pkg in [
    "presidio_analyzer", "presidio_anonymizer",
    "spacy", "thinc", "blis", "cymem", "preshed", "murmurhash", "srsly",
    "catalogue", "wasabi", "confection", "weasel", "spacy_legacy",
    "spacy_loggers", "langcodes", "phonenumbers", "webview",
    "en_core_web_sm",
    # Native (no-docling) parser. MUST be bundled, never excluded: on Intel
    # Macs this is the only parser there is, because the docling ML pack
    # cannot be built for x86_64. collect_all (not just hiddenimports) matters
    # for pypdfium2, which ships a native .dylib, and for ocrmac, which needs
    # its pyobjc Vision bindings.
    "pdfplumber", "pdfminer", "pypdfium2", "docx", "ocrmac",
]:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as exc:  # noqa: BLE001 - best-effort collection
        print(f"[spec] collect_all({pkg!r}) skipped: {exc}")

# Appended rather than written into the literal above: `tests/test_pyinstaller_
# spec.py` reads `datas` with ast.literal_eval to prove `.env` can never be
# bundled, and a call expression would blind that guard.
datas.append(_tldextract_snapshot())

# uvicorn loads its protocol/loop impls dynamically; our flat app packages
# are imported through routers but collect submodules to be safe.
#
# Every one of these MUST yield submodules. A package that yields none was
# unimportable, which means anything it imports dynamically is silently
# missing from the bundle — see the sys.path note at the top of this file for
# what that cost. Failing the build here is the whole point: signing,
# notarization and the smoke test all pass happily without these modules.
for pkg in ["uvicorn", "api", "db", "llm", "auth", "settings", "telemetry",
            "corpus", "deidentify", "parsing", "branding", "review",
            "triage", "jurisdictional", "retention", "ingest", "audit", "web",
            "determination", "letters", "mlpacks", "desktop", "modules"]:
    _found = collect_submodules(pkg)
    if not _found:
        raise SystemExit(
            f"[spec] FATAL: collect_submodules({pkg!r}) found nothing.\n"
            f"       {pkg!r} is not importable from this interpreter, so every\n"
            f"       module in it that is imported dynamically would be MISSING\n"
            f"       from the frozen app — which starts, signs and notarizes\n"
            f"       fine, then dies on the user's machine.\n"
            f"       sys.path[0] = {sys.path[0]!r}"
        )
    hiddenimports += _found

# The eleven Stage 4 check prompts are imported ONLY via importlib in
# `llm.prompts.check_shared.get_prompt`, and `CHECK_PROMPTS` resolves them all
# at import time — so a single missing one is fatal on launch. They are the
# most load-bearing dynamic imports in the app; prove they are here.
_expected_checks = {
    f"llm.prompts.{m}"
    for m in __import__(
        "llm.prompts.check_shared", fromlist=["_CHECK_MODULE_NAMES"]
    )._CHECK_MODULE_NAMES.values()
}
_missing_checks = sorted(_expected_checks - set(hiddenimports))
if _missing_checks:
    raise SystemExit(
        "[spec] FATAL: these Stage 4 check prompt modules would not be "
        f"bundled: {_missing_checks}"
    )
print(f"[spec] collected {len(_expected_checks)} check prompt modules")

hiddenimports += ["app", "config", "resources", "pipeline"]

# Bundle the FULL standard library.
#
# PyInstaller only pulls the stdlib modules the app itself imports. Downloadable
# ML packs (docling / torch / transformers, activated onto sys.path at runtime)
# import stdlib modules the base app never touches — e.g. transformers needs
# `filecmp`, which was missing and broke every parse in the shipped .app. A pack
# cannot supply stdlib; it has to come from the frozen interpreter. Shipping the
# whole stdlib (a few MB) kills this entire class of bug for any future pack.
_STDLIB_SKIP = {
    "antigravity", "this", "idlelib", "lib2to3", "test", "turtle", "turtledemo",
    "tkinter", "msvcrt", "winreg", "winsound", "nt", "ossaudiodev", "spwd",
    "crypt", "nis", "pydoc_data",
}
hiddenimports += [
    m for m in sys.stdlib_module_names
    if not m.startswith("_") and m not in _STDLIB_SKIP
]

excludes = [
    "torch", "torchvision", "docling", "docling_core", "docling_parse",
    "transformers", "accelerate", "cv2", "rapidocr", "rapidocr_onnxruntime", "onnxruntime",
    "sympy", "moto", "pytest", "mypy", "ruff", "black", "faker", "ecfr_mcp",
    "federal_register_mcp",
    "matplotlib", "notebook", "IPython", "tkinter", "tk", "tcl",
    "sklearn", "scikit-learn",
]

a = Analysis(
    ["src/desktop/main.py"],
    pathex=["src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VIA",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    target_arch=_TARGET_ARCH,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="VIA",
)
app = BUNDLE(
    coll,
    name="VIA.app",
    icon=None,
    # Renamed with the product, deliberately and once. macOS keys the
    # code-signing identity, the notarization ticket and TCC grants (the
    # microphone permission a user has already granted) to this string, so
    # changing it makes VIA a different app to the OS and re-prompts for
    # everything. That is a migration cost, and there is nothing to migrate:
    # the product is pre-release with no installed base. Pre-release is the
    # only moment this is free -- after a customer has it, every future
    # version must keep this string or break their permissions and updates.
    bundle_identifier="com.via.desktop",
    info_plist={
        "CFBundleName": "VIA",
        "CFBundleDisplayName": "VIA — Virtual IRB Assistant",
        # Short string is what a person sees; CFBundleVersion carries the
        # commit, so a support question is one `PlistBuddy` away.
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": BUILD_VERSION,
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "12.0",
        "LSApplicationCategoryType": "public.app-category.medical",
        # Shown in the macOS permission prompt the first time an analyst uses
        # the mic button. Required alongside the audio-input entitlement, or
        # getUserMedia() fails silently in WKWebView.
        "NSMicrophoneUsageDescription": (
            "VIA uses the microphone only when you choose to dictate "
            "feedback. Speech is transcribed on this machine; no audio is "
            "stored or sent anywhere."
        ),
    },
)
