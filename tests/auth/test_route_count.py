"""The admin route count in the docs is a fact, so a test owns it.

design.md §16.4 and CLAUDE.md both state how many route decorators the three
router-level gates cover. That figure has been wrong four times. Each wrong
answer was plausible — the near-miss is 72, which is what you get from any
pattern anchored on the literal `@router.`, because two routers in
`src/api/admin/` are not named plain `router`: `kb.py`'s `_context_router` and
`modules.py`'s `catalog_router`. `test_the_naive_pattern_still_undercounts`
below derives that 72 rather than asserting it, and this docstring said 63
until 2026-09-05 — the figure from before `catalog_router` existed, and the
fifth wrong number in a file whose subject is wrong numbers.

A number in prose that nobody re-derives is a number that drifts. This
re-derives it on every run and names both files to update.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"

#: The count design.md §16.4 and CLAUDE.md both state. Change this only
#: together with those two files — that is the point of the test.
DOCUMENTED_ADMIN_ROUTES = 75

#: The counting method, in one place. `[A-Za-z_0-9]*` before `router` is
#: load-bearing: it matches `@router.`, `@admin_router.` and
#: `@_context_router.` alike. Anchored at line start so a decorator mentioned
#: inside a docstring or a comment is not counted.
_DECORATOR = re.compile(
    r"^@[A-Za-z_0-9]*router\.(get|post|put|patch|delete)\(", re.MULTILINE
)


def _count_route_decorators(paths) -> dict[str, int]:
    return {
        str(p.relative_to(SRC)): len(_DECORATOR.findall(p.read_text()))
        for p in sorted(paths)
    }


def test_the_documented_admin_route_count_is_the_real_one():
    """Mutations: add or delete a route in any `src/api/admin/*.py` file
    without updating `DOCUMENTED_ADMIN_ROUTES`, design.md §16.4 and
    CLAUDE.md. This fails, naming the per-file breakdown so the new total is
    obvious rather than something to re-count by hand.
    """
    per_file = _count_route_decorators((SRC / "api" / "admin").glob("*.py"))
    total = sum(per_file.values())
    assert total == DOCUMENTED_ADMIN_ROUTES, (
        f"src/api/admin/ now has {total} route decorators, not "
        f"{DOCUMENTED_ADMIN_ROUTES}. Update this constant, design.md §16.4 "
        f"and CLAUDE.md together. Breakdown: "
        f"{ {k: v for k, v in per_file.items() if v} }"
    )


def test_the_naive_pattern_really_does_undercount():
    """Pins WHY the documented method is written the way it is.

    Without this, someone simplifying `_DECORATOR` to the obvious
    `^@router\\.` would still see the suite pass after "fixing" the constant
    downward, and the next wrong number would be indistinguishable from a real
    route being deleted. This says out loud that the two patterns disagree,
    and by how much.

    Two routes are missed by the naive pattern now, not one: `kb.py`'s
    `@_context_router.get(...)`, and `modules.py`'s `@catalog_router.get("")`
    — the module catalogue, which any administrator may read while every write
    beside it stays with the system tier (2026-09-05).
    """
    naive = re.compile(r"^@router\.(get|post|put|patch|delete)\(", re.MULTILINE)
    files = list((SRC / "api" / "admin").glob("*.py"))
    naive_total = sum(len(naive.findall(p.read_text())) for p in files)
    real_total = sum(_count_route_decorators(files).values())
    assert real_total - naive_total == 2, (
        "The documented method exists because two routers in src/api/admin/ "
        "are not named plain `router` (`kb._context_router` and "
        "`modules.catalog_router`). If that is no longer true, simplify "
        "_DECORATOR and the design.md §16.4 note along with it."
    )


def test_both_documents_state_the_same_number():
    """design.md and CLAUDE.md are two copies of one fact. A change that
    updates only one of them is how the figure went wrong before."""
    design = (ROOT / "design.md").read_text()
    claude = (ROOT / "CLAUDE.md").read_text()
    n = str(DOCUMENTED_ADMIN_ROUTES)
    assert f"**{n}** route decorators, replacing" in design
    assert f"now cover **{n}** route decorators between them" in design
    assert f"3 router declarations now cover {n}" in claude
