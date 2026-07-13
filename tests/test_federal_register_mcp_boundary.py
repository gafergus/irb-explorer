"""federal_register_mcp is comparison-only (per the user's explicit ask:
"add federal-register-mcp for comparing reg ONLY. Allow nothing else.").

Structural guard, not just convention: nothing under src/ may import it
except its own package and its designated caller
(scripts/check_federal_register.py, and by extension
scripts/verify_corpus_current.py which imports that script). It must never
be reachable from an API route, the LLM gateway, or any runtime request
path — mirrors the existing eCFR-MCP "refresh-only" boundary
(CLAUDE.md, design.md §13/§14).
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"

ALLOWED_IMPORTERS = {
    SRC_DIR / "federal_register_mcp" / "client.py",
    SRC_DIR / "federal_register_mcp" / "federal_register.py",
    SCRIPTS_DIR / "check_federal_register.py",
}


def _imports_federal_register_mcp(path: Path) -> bool:
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name.split(".")[0] == "federal_register_mcp" for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] == "federal_register_mcp":
                return True
    return False


def test_only_its_own_package_and_the_check_script_import_it():
    offenders = []
    for path in SRC_DIR.rglob("*.py"):
        if path in ALLOWED_IMPORTERS:
            continue
        if _imports_federal_register_mcp(path):
            offenders.append(str(path.relative_to(REPO_ROOT)))
    assert not offenders, (
        "federal_register_mcp must be comparison-only — found unexpected "
        f"importers: {offenders}"
    )


def test_not_wired_as_an_llm_tool():
    """The Anthropic Messages API tool surface is fixed and deterministic
    (design.md §13) — grep the LLM gateway/tool-definition modules for the
    package name to catch an accidental future wiring."""
    llm_dir = SRC_DIR / "llm"
    offenders = [
        str(p.relative_to(REPO_ROOT))
        for p in llm_dir.rglob("*.py")
        if "federal_register_mcp" in p.read_text()
    ]
    assert not offenders, f"federal_register_mcp referenced in LLM gateway code: {offenders}"
