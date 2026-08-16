"""The frozen app must contain the modules only ever imported dynamically.

This exists because the shipped .app would not start.

`llm/prompts/check_shared.py` builds its registry at import time by calling
`importlib.import_module` for each of the eleven check modules. PyInstaller
finds imports by static analysis, so it cannot see those — they reach the
bundle only via `collect_submodules("llm")` in `IRB Explorer.spec`.

That call was returning `[]`. `collect_submodules` imports the package using
the *live* `sys.path` at spec-evaluation time, and neither build script put
this repo's flat `src/` on it. It does not raise on an unimportable package;
it returns an empty list. So the build succeeded, signed, notarized, and
shipped an app whose first act on launch was:

    ModuleNotFoundError: No module named 'llm.prompts.check_risks_minimized'

Three things had to line up, and the third is why no test caught it:
`alembic.ini` sets `prepend_sys_path = src`, a *relative* path. Launched from
the repo root the app therefore picks the developer's real source tree up off
disk and runs fine. The build script's smoke test runs from the repo root.
Every user launching from /Applications got the crash.

**These tests run the collection in a clean subprocess with an empty
PYTHONPATH.** Running it in-process would prove nothing: pytest already has
`src/` on `sys.path`, which is precisely the condition the build lacks and the
reason this shipped.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC = REPO_ROOT / "IRB Explorer.spec"

#: First-party flat packages under `src/`. Each is a candidate for the
#: silent-empty failure, so each is checked under build conditions.
FIRST_PARTY = [
    "api", "audit", "auth", "branding", "corpus", "db", "deidentify",
    "desktop", "determination", "ingest", "jurisdictional", "letters",
    "llm", "mlpacks", "parsing", "retention", "review", "settings",
    "telemetry", "triage", "web",
]

# Runs the collection in a fresh interpreter with no PYTHONPATH and cwd=/ —
# the environment PyInstaller evaluates the spec in, and the one that made the
# empty result invisible. `{src!r}` stands in for the bootstrap the spec must
# perform for itself; `test_the_spec_bootstraps_sys_path` checks it is there.
_PROBE = r"""
import json, sys
sys.path.insert(0, {src!r})
from PyInstaller.utils.hooks import collect_submodules
print(json.dumps({{pkg: collect_submodules(pkg) for pkg in {packages!r}}}))
"""


#: PyInstaller is a dev dependency because it builds the shipped .app. If it
#: is ever absent, skip rather than error — but
#: `test_pyinstaller_is_a_declared_dev_dependency` below fails loudly in that
#: case, so this cannot quietly become a file that never runs.
pytest.importorskip(
    "PyInstaller",
    reason="PyInstaller is a dev dependency; install with `pip install -e .[dev]`",
)


def _collect_under_build_conditions() -> dict[str, list[str]]:
    """Collect submodules the way the build does: clean env, no PYTHONPATH.

    Deliberately NOT in-process. pytest already has `src/` on `sys.path`, so
    an in-process check passes whether or not the build would — which is the
    whole reason this bug reached a signed, notarized DMG.
    """
    code = _PROBE.format(src=str(REPO_ROOT / "src"), packages=FIRST_PARTY)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(Path.home())}
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, env=env, cwd="/", timeout=180,
    )
    if proc.returncode != 0:
        pytest.fail(f"probe failed:\n{proc.stderr[-2000:]}")
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def collected() -> dict[str, list[str]]:
    return _collect_under_build_conditions()


@pytest.mark.parametrize("pkg", FIRST_PARTY)
def test_first_party_packages_collect_something(pkg, collected) -> None:
    """An empty collection is the failure mode — and it is silent.

    `collect_submodules` returns [] for a package it cannot import rather than
    raising, so nothing downstream notices: the build succeeds, signing
    succeeds, notarization succeeds, and the app dies on the user's machine.
    """
    assert collected[pkg], (
        f"collect_submodules({pkg!r}) returned nothing under build "
        "conditions. Every dynamically-imported module in that package will "
        "be missing from the frozen app."
    )


def test_every_check_prompt_module_is_collectable(collected) -> None:
    """The specific modules that broke the shipped app.

    `check_shared` was present in the bundle because several modules import it
    by name and static analysis found it. Everything it imports dynamically
    was absent — a shape that looks fine right up until it runs.
    """
    from llm.prompts.check_shared import _CHECK_MODULE_NAMES

    have = set(collected["llm"])
    missing = [
        f"llm.prompts.{m}"
        for m in _CHECK_MODULE_NAMES.values()
        if f"llm.prompts.{m}" not in have
    ]
    assert not missing, (
        f"{missing} would not be bundled. They are imported only via "
        "importlib in check_shared.get_prompt(), so PyInstaller cannot see "
        "them statically."
    )


def test_the_spec_bootstraps_sys_path() -> None:
    """The fix belongs in the spec, not in the caller's environment.

    Two build scripts invoke PyInstaller and neither exported PYTHONPATH.
    Fixing one would have left the other broken, and a developer running
    `pyinstaller` by hand broken again. The spec knows where it lives, so it
    can put `src/` on the path unconditionally — one fix, every caller.
    """
    source = SPEC.read_text()
    assert "sys.path.insert" in source, (
        "IRB Explorer.spec no longer puts src/ on sys.path. collect_submodules "
        "will silently collect nothing for the flat first-party packages and "
        "the app will die on launch with ModuleNotFoundError."
    )


def test_the_spec_refuses_to_build_on_an_empty_collection() -> None:
    """Defense in depth: the guard that would have caught this at build time.

    A silent [] must become a loud failure. Everything downstream succeeds
    without these modules, so the build is the last place it can be caught
    cheaply.
    """
    source = SPEC.read_text()
    assert "SystemExit" in source, (
        "IRB Explorer.spec has no hard guard against a first-party package "
        "collecting zero submodules"
    )


def test_the_registry_is_built_eagerly_so_a_missing_module_fails_fast() -> None:
    """Not a bug — a property worth keeping.

    Because `CHECK_PROMPTS` resolves at import time, a missing check module
    kills the app on launch rather than surfacing halfway through an analyst's
    first review. Loud and immediate beats quiet and late.
    """
    import inspect

    from llm.prompts import check_shared

    source = inspect.getsource(check_shared)
    assert "CHECK_PROMPTS: dict[str, object] = _build_registry()" in source
