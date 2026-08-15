"""Wire shape for lint flags, plus the read-time helpers the API uses.

Lint results are computed **on read, never stored**. There is no column and no
staleness: an analyst who edits a finding's text sees the flags update on the
next fetch. The cost is a handful of regex passes over a few paragraphs.

Everything here is advisory. ``StyleSettings.lint_enabled`` turns the display
off; ``lint_blocking`` (default False, SME ask HV5) is the only thing that could
ever make a flag consequential, and if it is ever turned on it acts at
``confirm_letter`` — never at draft, because letters are drafts until confirmed
(hard constraint #6).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from style.lint import LintFlag, lint_quotable


class LintFlagOut(BaseModel):
    """One vocabulary/register flag, anchored to a span of the linted text.

    ``start``/``end`` index the string the caller passed in, so the frontend can
    highlight without re-running anything. ``matched`` is echoed back for the
    hover card — it is the analyst's own (or the model's own) text being shown
    to them, not new content.
    """

    model_config = ConfigDict(extra="forbid")

    code: str
    start: int
    end: int
    matched: str
    suggestion: str
    rationale: str
    severity: str


def to_out(flags: list[LintFlag]) -> list[LintFlagOut]:
    return [
        LintFlagOut(
            code=f.code,
            start=f.start,
            end=f.end,
            matched=f.matched,
            suggestion=f.suggestion,
            rationale=f.rationale,
            severity=f.severity,
        )
        for f in flags
    ]


def lint_field(text: str | None, *, enabled: bool = True) -> list[LintFlagOut]:
    """Lint one analyst-facing prose field for display.

    Uses :func:`lint_quotable`, not ``lint_prose``: every field this reaches —
    a finding, a stipulation, a determination rationale — routinely quotes the
    protocol, and an analyst must never be flagged for the investigator's
    vocabulary (SME ask 3.4 Q6). Returns [] when disabled or empty.
    """
    if not enabled or not text:
        return []
    return to_out(lint_quotable(text))


def error_count(flags: list[LintFlagOut]) -> int:
    return sum(1 for f in flags if f.severity == "error")
