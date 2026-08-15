"""E2 — Stipulation language conventions.

ANSWERED 2026-08-15. The SME's final answer packet (MR edits 08.15.26),
ask 2.1, supplied four real stipulations and four rulings. Everything in this
module derives from them, and nothing else. The exemplars, verbatim:

1. "The consent form is missing the risks associated with the blood draw.
    Please see the consent form template and add these risks accordingly."
2. "Please clarify which team members will obtain consent. Additionally,
    revise the protocol to include the location in which you plan to obtain
    consent."
3. "Will the investigational drug be administered at intervals consistent
    with SOC guidelines? Please add this information to the protocol."
4. "The IFU for the device was not included in your submission. Please attach
    it for review."

What they establish, read alongside the SME's answers:

**Tone is free.** Ask 2.1 Q2 asked directive or interrogative. The answer:
"It doesn't matter – whatever helps get the answers we need to meet the .111
criteria." Exemplars 1 and 4 are directive, 2 is a directive pair, 3 is
interrogative. So this module does NOT enforce a tone. The previous
placeholder had a `_PLACEHOLDER_TONE` switch; picking one would have been
inventing a rule the SME declined to make.

**Shape.** State the deficiency, then the request. Address the investigator
directly, in the second person. Name the document that has to change —
every one of the four does ("the consent form", "the protocol", "your
submission").

**Specificity is permitted, not required.** Ask 2.1 Q3 asked whether
stipulations cite line or page numbers. The answer: "They can." None of the
four exemplars does.

**No deadlines.** Ask 2.1 Q4: "No deadlines are needed for this tool. If the
user(s) want to add deadlines on their own, they can." So there is no
deadline field, no deadline tracking, and no rendered due date per
stipulation — an analyst who wants one types it into the text.

**Citations stay.** None of the four exemplars carries a parenthetical
citation, and it was tempting to drop them. But ask 2.1 Q3 was about line and
page numbers, not regulatory citations, and ask 1.1 asks for "stipulations
that are based on regulatory findings" — so the citation is rendered, as it
was before. The letter generator proves every one resolves against the corpus
first (hard constraint #1,
`letters/generator.py::_validate_citations`), and `citation_label` renders the
human form: "45 CFR 46.116", never the internal `45_CFR_46.116` key. Pass
``show_citations=False`` for a letter that should read without them.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The E2 conventions are defined. Kept as a flag because callers branched on
#: it while the module was a placeholder.
E2_DEFINED = True

#: The SME's four exemplars, verbatim. The single source of truth for how a
#: stipulation reads in this product: the register baseline in
#: ``evals/letters/`` is built from these, and the drafting prompt guidance in
#: ``determination/stipulation_drafting.py`` is derived from them.
#:
#: Ask 3.1 (HV2) asked for 5–10 prose exemplars and was answered "WILL ADD
#: LATER"; nothing followed and the ask cycle has closed. These four are the
#: only IRB prose the SMEs ever supplied, so they carry that weight too.
SME_EXEMPLARS: tuple[str, ...] = (
    "The consent form is missing the risks associated with the blood draw. "
    "Please see the consent form template and add these risks accordingly.",
    "Please clarify which team members will obtain consent. Additionally, "
    "revise the protocol to include the location in which you plan to obtain "
    "consent.",
    "Will the investigational drug be administered at intervals consistent "
    "with SOC guidelines? Please add this information to the protocol.",
    "The IFU for the device was not included in your submission. Please "
    "attach it for review.",
)


@dataclass(frozen=True)
class Stipulation:
    """One contingent-approval stipulation, as the investigator reads it."""

    seq: int
    text: str
    #: Human citation as the PI would read it, e.g. "45 CFR 46.116" — already
    #: resolved by ``corpus.loader.citation_label``. Never the internal section
    #: ID (``45_CFR_46.116``); that is a lookup key, not something a letter
    #: says. Carried on the record whether or not it is rendered.
    citation: str


def format_stipulation(stip: Stipulation, *, show_citations: bool = True) -> str:
    """Render one stipulation line.

    ``N. <text>`` — and, only when asked for, a trailing citation. The text is
    the analyst's, terminal punctuation and all; this function does not
    rewrite it. A stipulation that ends in a question mark (exemplar 3) must
    survive rendering as a question.
    """
    text = stip.text.strip()
    if not text.endswith((".", "?", "!")):
        text += "."
    if show_citations and stip.citation and stip.citation != "—":
        return f"{stip.seq}. {text} ({stip.citation})"
    return f"{stip.seq}. {text}"


def render_stipulations(
    stips: list[Stipulation], *, show_citations: bool = True
) -> str:
    """Render the ``{{ stipulations }}`` letter slot as a numbered block."""
    if not stips:
        return "_No stipulations recorded._"
    return "\n".join(
        format_stipulation(s, show_citations=show_citations) for s in stips
    )
