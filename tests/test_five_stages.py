"""Five stages, and nothing in the product still names a sixth.

Decision D2 (SME round two, 2026-09-14): Stage 6 (post-approval) was an enum
value and a stage row with no package and no routes. It went with migration
0039, and a PI's response to a determination letter is reviewed inside
Stage 5. This test is what stops the name coming back from memory — a
stepper label, a sort order, a short-circuit tuple — one file at a time.

`alembic/versions/` is deliberately outside the scan: 0005 created the rows
and 0039 retired them, and both have to say the word to do it.
"""

from __future__ import annotations

import re
from pathlib import Path

from db.models import STAGE_ORDER, StageName

_REPO = Path(__file__).resolve().parents[1]
_SCANNED = (_REPO / "src", _REPO / "frontend" / "src")
_SUFFIXES = {".py", ".ts", ".tsx"}
_NAME = re.compile(r"POST_APPROVAL|post_approval")


def _product_files():
    for root in _SCANNED:
        for path in root.rglob("*"):
            if path.suffix in _SUFFIXES and "node_modules" not in path.parts:
                yield path


def test_stage_name_has_five_values() -> None:
    assert [s.value for s in StageName] == [
        "intake",
        "jurisdictional",
        "triage",
        "review",
        "determination",
    ]
    assert STAGE_ORDER == tuple(StageName)


def test_no_post_approval_reference_survives_in_src_or_frontend() -> None:
    offenders = [
        f"{path.relative_to(_REPO)}:{n}"
        for path in _product_files()
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if _NAME.search(line)
    ]
    assert offenders == [], (
        "post_approval is not a stage of this product (decision D2, "
        "2026-09-14); found in: " + ", ".join(offenders)
    )
