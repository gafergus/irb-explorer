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
