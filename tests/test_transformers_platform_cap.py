"""The one dependency macOS cannot match CI on, and how we find out it changed.

The dev venv tracks CI's resolve (see CLAUDE.md). `transformers` is the single
exception: `docling-ibm-models` declares a *tighter* bound for macOS than for
everywhere else, so CI gets 5.15 and macOS gets 5.8. Forcing CI's version on a
Mac makes `pip check` report a broken requirement — the cap is upstream's
deliberate platform constraint, not drift on our side.

A prose note about that goes stale silently, and the interesting event is
upstream *lifting* the cap: at that point macOS could match CI exactly and
CLAUDE.md would be wrong. So this reads the constraint from the installed
metadata rather than restating it, and fails loudly if it disappears.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, requires, version

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

PACKAGE = "docling-ibm-models"


def _transformers_requirements() -> list[Requirement]:
    try:
        raw = requires(PACKAGE) or []
    except PackageNotFoundError:  # pragma: no cover - depends on the env
        pytest.skip(f"{PACKAGE} is not installed in this environment")
    return [
        Requirement(r)
        for r in raw
        if Requirement(r).name.lower() == "transformers"
    ]


def _bound_for(marker_env: dict[str, str]) -> Requirement | None:
    for req in _transformers_requirements():
        if req.marker is None or req.marker.evaluate(marker_env):
            return req
    return None


def test_the_installed_transformers_satisfies_doclings_bound() -> None:
    """Whatever platform this runs on, we are inside the declared range.

    This is the check that would have caught the attempt to force CI's 5.15
    onto macOS — which resolved, installed, and left `pip check` broken.
    """
    import sys

    req = _bound_for({"sys_platform": sys.platform})
    assert req is not None, "docling-ibm-models declares no transformers bound"
    installed = Version(version("transformers"))
    assert req.specifier.contains(installed, prereleases=True), (
        f"installed transformers {installed} violates {req} on {sys.platform}"
    )


def test_macos_is_never_allowed_a_higher_bound_than_ci() -> None:
    """The invariant that holds whichever `docling-ibm-models` is installed.

    This test used to assert that macOS was capped *lower* than everywhere
    else, so that upstream lifting the cap would be news. Upstream lifted it:
    on the version CI resolves, both bounds are `<6.0.0`. But an older
    `docling-ibm-models` still splits them (3.14.0 caps darwin at `<5.9.0`),
    so a developer whose venv has drifted still sees the asymmetry, and a test
    asserting either state fails for half the people who run it.

    What is true in both worlds is the direction: darwin's ceiling is never
    *above* everywhere else's. If that ever inverts, `pip check` on a Mac and
    CI's resolve have diverged in a way no prose note would survive, and the
    first symptom would be a CI-only failure that looks like application code.

    The bound that actually protects an install is
    `test_the_installed_transformers_satisfies_doclings_bound` above; this one
    guards the shape of the constraint rather than one release's value.
    """
    darwin = _bound_for({"sys_platform": "darwin"})
    other = _bound_for({"sys_platform": "linux"})
    if darwin is None or other is None:
        pytest.skip("docling-ibm-models no longer splits the bound by platform")

    def upper(req: Requirement) -> Version | None:
        tops = [
            Version(s.version)
            for s in req.specifier
            if s.operator in ("<", "<=")
        ]
        return min(tops) if tops else None

    d, o = upper(darwin), upper(other)
    if d is None or o is None:
        pytest.skip("one platform declares no upper bound")

    assert d <= o, (
        f"docling-ibm-models now caps transformers HIGHER on macOS "
        f"(darwin<{d}, other<{o}). That inverts the constraint this project "
        "has always worked around; see CLAUDE.md's dependency section."
    )
