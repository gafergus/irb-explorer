"""Our packages must win against the PyPI distributions they share a name with.

`src/ecfr_mcp/` and `src/federal_register_mcp/` are ours. They are also the
names of real PyPI distributions that this project depends on (`ecfr-mcp`,
`federal-register-mcp`, invoked via `uvx` for corpus refresh). Both install a
top-level package with exactly our name, so whichever appears first on
`sys.path` wins.

`PYTHONPATH=src` is what makes ours win, and it is set in the Makefile, in CI,
and in the desktop entrypoint. Drop it and imports resolve to the vendor's
package instead — which does not have our `client` module, so the failure is a
bare `ModuleNotFoundError: No module named 'ecfr_mcp.client'` that says
nothing about the actual cause. This test says it.

The collision became live when `ecfr-mcp` went 0.2.6 → 1.0.3 and reorganised
its modules. It is the same class of problem as naming our signal subsystem
`telemetry` to avoid shadowing the stdlib `signal` module (CLAUDE.md), except
here the shadow points the other way: the installed distribution shadows us.
"""

from __future__ import annotations

from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"

#: Our packages whose names collide with a dependency on PyPI.
COLLIDING = ["ecfr_mcp", "federal_register_mcp"]


@pytest.mark.parametrize("name", COLLIDING)
def test_our_package_wins_the_name(name: str) -> None:
    module = __import__(name)
    resolved = Path(module.__file__).resolve()
    assert resolved.is_relative_to(SRC), (
        f"{name!r} resolved to {resolved}, not to {SRC / name}. The PyPI "
        f"distribution of the same name is shadowing ours — run with "
        f"PYTHONPATH=src (the Makefile, CI and the desktop entrypoint all "
        f"set it)."
    )


@pytest.mark.parametrize("name", COLLIDING)
def test_the_collision_is_real_and_worth_guarding(name: str) -> None:
    """If the vendor ever stops shipping the name, this guard can retire.

    Asserted rather than assumed, so the test above cannot quietly become a
    tautology that passes because there is nothing left to collide with.
    """
    import importlib.util
    import sys

    without_src = [p for p in sys.path if Path(p).resolve() != SRC]
    finder_paths = [p for p in without_src if p]
    spec = None
    for entry in finder_paths:
        candidate = Path(entry) / name / "__init__.py"
        if candidate.exists():
            spec = candidate
            break
    if spec is None:
        pytest.skip(
            f"no installed distribution ships {name!r} any more; the guard "
            "above is now belt-and-braces rather than load-bearing"
        )
    assert importlib.util.find_spec(name) is not None
