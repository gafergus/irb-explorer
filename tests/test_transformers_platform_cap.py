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


def test_macos_is_still_capped_below_everywhere_else() -> None:
    """The asymmetry itself — asserted, so its removal is news.

    If this fails because the darwin bound now matches the non-darwin one,
    that is good news and an action: macOS can track CI exactly, and the
    "transformers cannot match CI on macOS" note in CLAUDE.md should go.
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
    if d is None or o is None or d >= o:
        pytest.fail(
            "docling-ibm-models no longer caps transformers lower on macOS "
            f"(darwin<{d}, other<{o}). macOS can now resolve the same version "
            "as CI — drop the exception from CLAUDE.md's dependency section."
        )
