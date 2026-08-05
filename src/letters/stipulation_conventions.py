"""E2 — Stipulation language conventions (PLACEHOLDER / dummy).

# OPEN: E2 — the SME-owned "stipulation language conventions" have NOT been
# delivered yet (SME_ASKS.md §E2: typical stipulation form, directive vs.
# interrogative tone, line-number specificity, deadline handling). Everything
# in this module is dummy placeholder scaffolding so the R6 determination /
# letter generator has a slot to call; REPLACE it wholesale when the SMEs
# return E2. Do not treat the wording produced here as approved copy.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Flip to True once the real E2 conventions are encoded here and SME-signed off.
E2_DEFINED = False

#: Dummy default tone until E2 specifies directive vs. interrogative.
_PLACEHOLDER_TONE = "directive"


@dataclass(frozen=True)
class Stipulation:
    """One contingent-approval stipulation (analyst-authored until E2)."""

    seq: int
    text: str
    #: Human citation as the PI reads it, e.g. "45 CFR 46.116" — already
    #: resolved by ``corpus.loader.citation_label``. Never the internal section
    #: ID (``45_CFR_46.116``); that is a lookup key, not something a letter says.
    citation: str


def format_stipulation(stip: Stipulation) -> str:
    """Return a single rendered stipulation line.

    DUMMY convention: ``N. <text> (<citation>)``. This is a stand-in for the
    real E2 house style (tone, specificity, deadlines) and must be replaced.
    """
    # OPEN: E2 — real conventions (tone/specificity/deadline) go here.
    text = stip.text.strip().rstrip(".")
    return f"{stip.seq}. {text}. ({stip.citation})"


def render_stipulations(stips: list[Stipulation]) -> str:
    """Render the ``{{ stipulations }}`` letter slot as a numbered block.

    Placeholder implementation for the R6 contingent letter; superseded by the
    SME-approved E2 conventions.
    """
    if not stips:
        return "_No stipulations recorded._"
    return "\n".join(format_stipulation(s) for s in stips)
