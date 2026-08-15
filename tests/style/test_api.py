"""Read-time lint surface: the wire shape and the enable switch.

The lint is computed on read and never stored, so these tests pin the two
things that could silently break: that spans still index the text the caller
passed, and that ``lint_enabled=False`` really produces nothing.
"""

from __future__ import annotations

import pytest

from style.api import LintFlagOut, error_count, lint_field, to_out
from style.lint import lint_prose

_BAD = "The system determined this is a high risk study for users."


def test_lint_field_returns_flags_for_bad_prose() -> None:
    flags = lint_field(_BAD)
    codes = {f.code for f in flags}
    assert "vocab.high_risk" in codes
    assert "register.the_system" in codes
    assert "register.user" in codes


def test_spans_index_the_string_that_was_passed_in() -> None:
    """The frontend highlights using these offsets without re-deriving."""
    for flag in lint_field(_BAD):
        assert _BAD[flag.start : flag.end] == flag.matched


def test_disabled_returns_nothing() -> None:
    assert lint_field(_BAD, enabled=False) == []


@pytest.mark.parametrize("text", [None, "", "   "])
def test_empty_input_returns_nothing(text: str | None) -> None:
    assert lint_field(text) == []


def test_clean_prose_returns_nothing() -> None:
    # "the Board determined", not "the IRB determined" — SME ask 3.4 Q5.
    clean = (
        "The Board determined that the study is greater than minimal risk and "
        "requires convened review under 45 CFR 46.111."
    )
    assert lint_field(clean) == []


def test_error_count_separates_severities() -> None:
    flags = lint_field(_BAD)
    assert error_count(flags) >= 1
    assert error_count(flags) < len(flags), "expected a mix of errors and warnings"


def test_out_model_forbids_extra_fields() -> None:
    with pytest.raises(Exception):
        LintFlagOut(
            code="x",
            start=0,
            end=1,
            matched="a",
            suggestion="b",
            rationale="c",
            severity="error",
            unexpected="oops",
        )


def test_to_out_preserves_order_and_content() -> None:
    raw = lint_prose(_BAD)
    out = to_out(raw)
    assert len(out) == len(raw)
    for a, b in zip(raw, out):
        assert (a.code, a.start, a.end, a.matched, a.severity) == (
            b.code,
            b.start,
            b.end,
            b.matched,
            b.severity,
        )


def test_flags_carry_a_suggestion_and_a_reason() -> None:
    """The hover card needs both; a flag with neither is unactionable."""
    for flag in lint_field(_BAD):
        assert flag.suggestion.strip()
        assert flag.rationale.strip()
