"""IRB Explorer.spec — the Anthropic key must never ship inside the .dmg.

Static AST checks against the spec file's literal `datas` and `excludes`
lists, rather than exec'ing the spec (which requires PyInstaller's runtime
Analysis/TOC machinery and would actually run the multi-minute bundling
step). This test only needs to prove: no `.env` entry in `datas`, and both
MCP client packages (ecfr_mcp, federal_register_mcp — comparison/refresh
tooling that must never reach the runtime bundle) are in `excludes`.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_FILE = REPO_ROOT / "IRB Explorer.spec"


def _literal_list(name: str) -> list:
    tree = ast.parse(SPEC_FILE.read_text())
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == name
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"no top-level literal assignment to {name!r} in {SPEC_FILE}")


def test_no_env_file_in_datas():
    datas = _literal_list("datas")
    for entry in datas:
        src = entry[0] if isinstance(entry, (tuple, list)) else entry
        assert not str(src).endswith(".env"), f".env must never be bundled: {entry!r}"


def test_mcp_client_packages_are_excluded():
    excludes = _literal_list("excludes")
    assert "ecfr_mcp" in excludes
    assert "federal_register_mcp" in excludes


def test_native_parser_packages_are_bundled_not_excluded():
    """The native parser must ship IN the app — it is the fallback for docling,
    which is itself excluded and delivered as an ML pack that cannot exist for
    Intel Macs (docling-parse publishes no x86_64 macOS wheel)."""
    excludes = _literal_list("excludes")
    for pkg in ("pdfplumber", "pypdfium2", "ocrmac", "docx", "pdfminer"):
        assert pkg not in excludes, f"{pkg} must not be excluded from the bundle"


def test_native_parser_packages_are_collected():
    spec_text = SPEC_FILE.read_text()
    for pkg in ("pdfplumber", "pypdfium2", "ocrmac", "docx"):
        assert pkg in spec_text, f"{pkg} must be named in the spec's collect list"


def test_microphone_entitlement_and_usage_description_are_present():
    """Voice dictation is dead in the signed app without BOTH of these.

    `getUserMedia()` inside the pywebview WKWebView needs the audio-input
    entitlement AND NSMicrophoneUsageDescription in the bundle Info.plist.
    Miss either and the mic button works under `make dev` and silently fails
    in the shipped .app — the exact class of bug that only surfaces after
    notarization.
    """
    entitlements = (REPO_ROOT / "entitlements.plist").read_text()
    assert "com.apple.security.device.audio-input" in entitlements, (
        "entitlements.plist is missing the microphone entitlement"
    )
    assert "NSMicrophoneUsageDescription" in SPEC_FILE.read_text(), (
        "IRB Explorer.spec info_plist is missing NSMicrophoneUsageDescription"
    )
