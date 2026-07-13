# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the IRB Explorer standalone macOS .app (Phase-0 POC).

Excludes the heavy torch/Docling parse stack (~800 MB) — parsing is lazy and
gets replaced by the lightweight parser in the slimming phase — while keeping
Presidio + spaCy (de-identification) and the FastAPI app. Bundles the runtime
data trees so `resource_root()` (== sys._MEIPASS when frozen) finds them.
"""
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [
    ("corpus", "corpus"),
    ("frontend/dist", "frontend/dist"),
    ("alembic", "alembic"),
    ("alembic.ini", "."),
    ("src/web/static", "src/web/static"),
    ("src/letters/templates", "src/letters/templates"),
    # Usage docs served by the in-app /docs viewer.
    ("README.md", "."),
    ("DEMO.md", "."),
    ("SME_REVIEW.md", "."),
    ("SME_ROADMAP.md", "."),
    ("SME_ASKS.md", "."),
    ("design.md", "."),
]
binaries = []
hiddenimports = []

# Packages with data files / compiled extensions / dynamic imports.
for pkg in [
    "presidio_analyzer", "presidio_anonymizer",
    "spacy", "thinc", "blis", "cymem", "preshed", "murmurhash", "srsly",
    "catalogue", "wasabi", "confection", "weasel", "spacy_legacy",
    "spacy_loggers", "langcodes", "phonenumbers", "webview",
]:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as exc:  # noqa: BLE001 - best-effort collection
        print(f"[spec] collect_all({pkg!r}) skipped: {exc}")

# uvicorn loads its protocol/loop impls dynamically; our flat app packages
# are imported through routers but collect submodules to be safe.
for pkg in ["uvicorn", "api", "db", "llm", "auth", "settings", "telemetry",
            "corpus", "deidentify", "parsing", "branding", "review",
            "triage", "jurisdictional", "retention", "ingest", "audit", "web",
            "determination", "letters", "mlpacks", "desktop"]:
    hiddenimports += collect_submodules(pkg)
hiddenimports += ["app", "config", "resources", "pipeline"]

excludes = [
    "torch", "torchvision", "docling", "docling_core", "docling_parse",
    "transformers", "cv2", "rapidocr", "rapidocr_onnxruntime", "onnxruntime",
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
    name="IRB Explorer",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="IRB Explorer",
)
app = BUNDLE(
    coll,
    name="IRB Explorer.app",
    icon=None,
    bundle_identifier="com.irbexplorer.desktop",
    info_plist={
        "CFBundleName": "IRB Explorer",
        "CFBundleDisplayName": "IRB Explorer",
        "CFBundleShortVersionString": "0.3.0",
        "CFBundleVersion": "0.3.0",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "12.0",
        "LSApplicationCategoryType": "public.app-category.medical",
    },
)
