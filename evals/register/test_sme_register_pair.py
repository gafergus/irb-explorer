"""The SME's own good/bad pair, run through the lint.

Ask HV2 asked the SME for 5-10 prose exemplars and was recorded as closed with
no answer ("WILL ADD LATER", nothing followed). On 2026-08-18 they arrived, and
in a better form than requested: the SAME review written well and written
poorly. A minimal pair makes register measurable rather than describable — the
difference between the two files is the whole specification.

`src/style/vocabulary.py::_SME_PAIR` encodes four rules read straight off that
difference. This asserts they discriminate: silent on the good version, firing
on the weak one. A rule that fires on both is measuring something other than
what the SME was demonstrating.
"""

from __future__ import annotations

import pathlib

import pytest

from style.lint import lint_markdown

HERE = pathlib.Path(__file__).parent
GOOD = (HERE / "sme_good.md").read_text()
WEAK = (HERE / "sme_weak.md").read_text()

#: The rules derived from this pair. Each is one concrete difference.
PAIR_RULES = {
    "register.vague_ask",
    "register.bare_subpart",
    "register.hearsay_attribution",
    "register.premature_certainty",
}

#: Rules the SME's OWN good example violates.
#:
#: Not a bug in the exemplar and not a bug in the lint — a genuine conflict
#: between two things the same SME told us, recorded here rather than resolved
#: unilaterally, because controlled vocabulary is SME-owned (CLAUDE.md).
#:
#:   vocab.full_board     ask 3.4 Q2 said the term is "convened". The good
#:                        example writes "routed for Full Board review".
#:   register.participant ask 3.4 Q1 picked "subject" outright. The good
#:                        example writes "enrolling participants with LEP".
#:
#: An answer to a question about preferred terms and the prose someone
#: actually writes are different evidence, and the prose is newer. Until the
#: SME reconciles them, both stay: the rules are warnings, not errors, so they
#: advise and do not block.
KNOWN_CONFLICTS = {"vocab.full_board", "register.participant"}


def _codes(text: str) -> set[str]:
    return {flag.code for flag in lint_markdown(text)}


@pytest.mark.parametrize("code", sorted(PAIR_RULES))
def test_the_weak_version_trips_every_rule_drawn_from_it(code: str) -> None:
    """Each rule must fire on the prose it was read off."""
    assert code in _codes(WEAK), f"{code} no longer detects the weak example"


@pytest.mark.parametrize("code", sorted(PAIR_RULES))
def test_the_good_version_trips_none_of_them(code: str) -> None:
    """The discriminating half. A rule that also fires on the SME's good
    prose would be teaching analysts to write worse."""
    assert code not in _codes(GOOD), (
        f"{code} fires on the SME's own good example — it is not measuring "
        "the difference between the two versions"
    )


def test_the_weak_version_is_lintier_overall() -> None:
    assert len(lint_markdown(WEAK)) > len(lint_markdown(GOOD))


def test_the_good_example_conflicts_only_where_recorded() -> None:
    """Surfacing beats smoothing over.

    If the good example starts tripping something new, either the lint gained
    a rule the SME's own prose violates — worth knowing before it reaches an
    analyst — or the exemplar was edited, which it never should be.
    """
    assert _codes(GOOD) <= KNOWN_CONFLICTS, (
        f"unexpected flags on the SME's good example: "
        f"{sorted(_codes(GOOD) - KNOWN_CONFLICTS)}"
    )


def test_the_conflicts_are_advisory_not_blocking() -> None:
    """The SME's own prose must never fail a check outright."""
    from style.vocabulary import RULES

    by_code = {r.code: r for r in RULES}
    for code in KNOWN_CONFLICTS:
        assert by_code[code].severity == "warning", (
            f"{code} is an error, but the SME's own good example violates it"
        )


def test_the_exemplars_are_verbatim() -> None:
    """These files are the reference, not a draft. The header says so; this
    checks the prose still carries the marks of the original."""
    assert "SME-authored" in GOOD and "SME-authored" in WEAK
    assert "Vivaer Stylus" in GOOD
    assert "Nonsignificant Risk (NSR) justification" in GOOD
    assert "The SI says the device is NSR" in WEAK
