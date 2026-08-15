"""Behaviour of the controlled-vocabulary linter."""

from __future__ import annotations

import pytest

from style.lint import (
    has_errors,
    line_number,
    lint_evidence_excerpt,
    lint_markdown,
    lint_prose,
    lint_quotable,
    mask_non_prose,
    summarize,
)
from style.vocabulary import RULES, get_rule, rule_codes


# --- banned vocabulary -------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("The study poses no risk to subjects.", "vocab.no_risk"),
        ("There are no risks associated with the survey.", "vocab.no_risk"),
        ("This is a high risk protocol.", "vocab.high_risk"),
        ("Report any adverse event to the IRB.", "vocab.adverse_event"),
        ("Serious adverse events must be reported.", "vocab.adverse_event"),
    ],
)
def test_banned_terms_flag_as_errors(text: str, code: str) -> None:
    flags = lint_prose(text)
    assert code in {f.code for f in flags}
    assert has_errors(flags)


def test_low_risk_flags_as_a_warning_not_an_error() -> None:
    """SME ask 3.4 Q3 (2026-08-15): "'Low risk' is not an official IRB
    determination. Something could be described in a protocol as 'low risk'
    though."

    Both halves are encoded: the rule still fires (it is not a determination),
    at warning severity (it is legitimate description). An error here would
    make correct prose unsendable.
    """
    flags = lint_prose("A low risk chart review.")
    assert "vocab.low_risk" in {f.code for f in flags}
    assert not has_errors(flags)


@pytest.mark.parametrize(
    "text",
    [
        "The research is minimal risk.",
        "This protocol is greater than minimal risk.",
        "Reportable new information must be submitted within five days.",
    ],
)
def test_approved_vocabulary_is_clean(text: str) -> None:
    assert lint_prose(text) == []


def test_greater_than_minimal_risk_does_not_trip_a_risk_rule() -> None:
    """The compound term must survive; it is the approved vocabulary."""
    flags = lint_prose("The IRB found the study greater than minimal risk.")
    assert flags == []


# --- register ----------------------------------------------------------------


def test_tech_register_flags_as_warning_not_error() -> None:
    flags = lint_prose("We will leverage the platform to onboard users.")
    codes = {f.code for f in flags}
    assert {"register.leverage", "register.onboard", "register.user"} <= codes
    assert not has_errors(flags)


def test_system_determined_is_an_error_not_a_warning() -> None:
    """Hard constraint #3: a determination is the IRB's, never the software's."""
    flags = lint_prose("The system determined that the protocol is approvable.")
    assert any(f.code == "register.the_system" and f.severity == "error" for f in flags)


def test_llm_tells_flag() -> None:
    flags = lint_prose("It is important to note that we must delve into the consent form.")
    codes = {f.code for f in flags}
    assert "llm.it_is_important" in codes
    assert "llm.delve" in codes


# --- exemptions --------------------------------------------------------------


def test_user_manual_is_exempt() -> None:
    """``ifu_user_manual`` is a DocumentKind; the phrase is product vocabulary."""
    assert lint_prose("Attach the user manual for the device.") == []


def test_user_outside_the_exempt_phrase_still_flags() -> None:
    flags = lint_prose("Attach the user manual, then survey each user.")
    assert [f.code for f in flags] == ["register.user"]
    assert flags[0].matched == "user"


# --- spans and offsets -------------------------------------------------------


def test_span_indexes_the_original_string() -> None:
    text = "The protocol is high risk overall."
    (flag,) = [f for f in lint_prose(text) if f.code == "vocab.high_risk"]
    assert text[flag.start : flag.end] == "high risk"


def test_flags_are_ordered_by_position() -> None:
    flags = lint_prose("We utilize a high risk design and leverage no risk claims.")
    assert [f.start for f in flags] == sorted(f.start for f in flags)


def test_line_number_is_one_indexed() -> None:
    text = "clean line\nanother\nthis is high risk\n"
    (flag,) = [f for f in lint_prose(text) if f.code == "vocab.high_risk"]
    assert line_number(text, flag.start) == 3


# --- markdown masking --------------------------------------------------------


def test_blockquoted_regulation_is_not_linted() -> None:
    """You cannot edit the CFR, so quoted regulation must never flag."""
    text = "> The IRB shall determine that risks are minimal risk to users.\n\nOur prose is clean.\n"
    assert lint_markdown(text) == []


def test_jinja_slots_are_not_linted() -> None:
    assert lint_markdown("Dear {{ high_risk_user }}, the review is complete.\n") == []


def test_frontmatter_is_not_linted() -> None:
    text = "---\ntitle: high risk template\n---\n\nThe review is complete.\n"
    assert lint_markdown(text) == []


def test_fenced_code_is_not_linted() -> None:
    text = "```\nrisk_level = 'high risk'\n```\n\nThe review is complete.\n"
    assert lint_markdown(text) == []


def test_inline_code_is_not_linted() -> None:
    assert lint_markdown("Set `adverse_event` in the payload.\n") == []


def test_masking_preserves_offsets_and_line_count() -> None:
    text = "---\na: 1\n---\n\n> quoted\n\nplain high risk prose\n"
    masked = mask_non_prose(text)
    assert len(masked) == len(text)
    assert masked.count("\n") == text.count("\n")
    (flag,) = [f for f in lint_markdown(text) if f.code == "vocab.high_risk"]
    assert text[flag.start : flag.end] == "high risk"


def test_prose_outside_masked_regions_still_flags() -> None:
    text = "> quoted high risk\n\nThe protocol is high risk.\n"
    flags = lint_markdown(text)
    assert len(flags) == 1
    assert line_number(text, flags[0].start) == 3


# --- summarize is content-free ----------------------------------------------


def test_summarize_returns_codes_and_counts_only() -> None:
    """The audit payload is built from this; it must never carry matched text."""
    flags = lint_prose("A high risk study with no risk and no risk again.")
    counts = summarize(flags)
    assert counts["vocab.no_risk"] == 2
    assert counts["vocab.high_risk"] == 1
    assert counts["_errors"] == 3
    assert counts["_warnings"] == 0
    assert all(isinstance(v, int) for v in counts.values())
    matched = {f.matched for f in flags}
    assert not any(m in str(counts) for m in matched if m)


def test_summarize_of_nothing_is_zeroed() -> None:
    assert summarize([]) == {"_errors": 0, "_warnings": 0}


# --- rule table integrity ----------------------------------------------------


def test_rule_codes_are_unique() -> None:
    codes = [rule.code for rule in RULES]
    assert len(codes) == len(set(codes))
    assert rule_codes() == frozenset(codes)


def test_every_rule_has_a_suggestion_and_rationale() -> None:
    for rule in RULES:
        assert rule.suggestion.strip(), rule.code
        assert rule.rationale.strip(), rule.code
        assert rule.severity in {"error", "warning"}, rule.code


def test_get_rule_round_trips() -> None:
    assert get_rule("vocab.high_risk").severity == "error"
    with pytest.raises(KeyError):
        get_rule("vocab.does_not_exist")


def test_empty_input_is_clean() -> None:
    assert lint_prose("") == []
    assert lint_markdown("") == []


# --- quoted text is never linted (SME ask 3.4 Q6, 2026-08-15) ----------------
#
# Asked which legitimate IRB phrases contain the banned words, the SME
# answered: "I am not sure what this is getting at – investigators need to be
# able to describe the risks of their study." That is the rule. An analyst
# quoting a protocol is reporting words, not choosing them, and a linter that
# flags them is one analysts learn to skim past — which costs more than the
# rule is worth.


def test_a_quoted_protocol_phrase_is_not_flagged() -> None:
    flagged = lint_quotable(
        'The protocol states "this is a low risk chart review", which does not '
        "match the procedures described in section 4."
    )
    assert flagged == []


def test_the_analysts_own_words_are_still_flagged() -> None:
    """The exemption is for quotation, not for the whole field."""
    flags = lint_quotable("This is a low risk chart review.")
    assert "vocab.low_risk" in {f.code for f in flags}


def test_only_the_quoted_span_is_exempt() -> None:
    """A quotation does not silence the sentence around it."""
    flags = lint_quotable(
        'The investigator writes "no risk of bleeding"; the protocol is a '
        "high risk study."
    )
    codes = {f.code for f in flags}
    assert "vocab.high_risk" in codes
    assert "vocab.no_risk" not in codes


def test_curly_quotes_are_honoured() -> None:
    assert lint_quotable("The protocol says “a high risk cohort”.") == []


def test_an_unpaired_quote_cannot_silence_the_document() -> None:
    """A single stray quote must not swallow everything after it — that would
    turn one typo into a silent lint."""
    flags = lint_quotable(
        'The protocol says "this is fine.\n\nThe study is a high risk trial.'
    )
    assert "vocab.high_risk" in {f.code for f in flags}


def test_an_evidence_excerpt_is_never_linted() -> None:
    """It is a verbatim protocol quotation in its entirety."""
    assert lint_evidence_excerpt("This is a high risk, no risk study.") == []


def test_lint_prose_still_lints_quotes() -> None:
    """The unquoted linter is unchanged — templates and house copy quote
    nothing and should be held to the full rules."""
    flags = lint_prose('The protocol states "this is a high risk study".')
    assert "vocab.high_risk" in {f.code for f in flags}
