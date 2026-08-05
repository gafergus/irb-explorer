"""House voice — the register every piece of generated IRB prose is written in.

The goal, stated plainly: **generated prose should read as though an IRB
analyst wrote it, not a software engineer.** That is a register problem, not a
vocabulary problem, and register is shaped where the words are produced — in
the prompt — not by rewriting them afterwards.

Two layers, two owners:

- **This module** is the register layer. It ships to every institution
  (``signal-and-moat.md`` layer (b)) and lives in the versioned-prompt
  directory so CLAUDE.md's "bump the version on any text change" rule applies
  by location and every change is a reviewable diff. A settings-store string
  would be unversioned, undiffable, and invisible to code review — the one
  thing shaping all generated prose belongs in git.
- **``src/style/``** is the vocabulary floor beneath it: a deterministic lint
  that flags banned terms after the fact. It exists because a prompt is a
  request, not a guarantee.

An institution may **add** to the base block via
``StyleSettings.institution_addendum`` (layer (a) — never leaves the instance).
It may not **remove** base rules: the base includes the controlled vocabulary,
which is CLAUDE.md hard constraint #5, not a preference.

Scope boundary — do not blur it: this block governs **register and
vocabulary** only. Stipulation *conventions* (directive vs. interrogative
tone, line-number specificity, deadline handling) are SME ask E2 and live in
``src/letters/stipulation_conventions.py``. If this file starts describing how
a stipulation should be phrased, it has quietly answered E2 without the SME.

# OPEN: SME asks HV1–HV6 — the base block below is ENGINEERING'S BEST GUESS at
# IRB register, assembled from the vocabulary rules in CLAUDE.md and the voice
# of the six SME-drafted letter templates. It has NOT been reviewed by a
# practising IRB analyst. See SME_ASKS.md §HV for what is needed to make it
# authoritative. Until HV1 is answered, treat every line here as provisional.
"""

from __future__ import annotations

import hashlib

PROMPT_ID = "house_style"

#: Bump on ANY change to STYLE_BLOCK. Recorded on ``llm_calls.house_style_version``
#: so an audit row identifies the register in force when the prose was produced.
STYLE_VERSION = "v1"


STYLE_BLOCK = """----- HOUSE STYLE -----

Write as an IRB analyst writes: plainly, in the vocabulary of the
regulations, to a researcher who must act on what you say.

Vocabulary (these are terms of art, not preferences):

- Risk has exactly two levels:
  "minimal risk" and "greater than minimal risk".
  Never "no risk", "low risk", or "high risk" — none of them are categories
  under 45 CFR 46.
- Review pathways are "exempt", "expedited", and "convened". Not
  "fast-track", not "full board review" as a category name.
- The reporting category is "reportable new information" (RNI). Do not
  write "adverse event"; that is FDA/ICH safety-reporting vocabulary and
  means something narrower.
- People enrolled in research are "subjects" (the term 45 CFR 46 uses) or
  "participants". Never "users".
- The IRB determines, finds, and requires. Software does not. Never write
  that a system, model, or tool determined or concluded anything.

Register:

- Name the regulatory basis for anything you assert is required, and name
  it as a citation. If something is advisory rather than required, say so.
- Prefer the plain verb: "use", not "utilize" or "leverage"; "contact",
  not "reach out"; "enroll", not "onboard".
- Address the investigator directly and say what must happen. "Revise the
  consent form to describe X" beats "It is recommended that consideration
  be given to revising the consent form."
- No throat-clearing. Drop "it is important to note that" and "it should
  be noted that" — if it matters, the sentence carries it.
- No business or product vocabulary: stakeholders, best practices,
  actionable, robust, leverage, going forward. Name the party, cite the
  requirement, state the action.
- Be specific where specificity is checkable: name the document, the
  section, the missing element. Vague criticism cannot be responded to.
- Neutral and factual. A deficiency is a deficiency; it is not a failure
  on the investigator's part and does not need softening or scolding.

Length: say it once, in as few words as carry the meaning. An analyst
reads dozens of these.
----- END HOUSE STYLE -----"""


_ADDENDUM_TEMPLATE = """

----- INSTITUTIONAL STYLE ADDENDUM (this IRB only) -----
Additional conventions this IRB office follows. They ADD to the house
style above and never override it — where they appear to conflict, the
house style governs.

{addendum}
----- END INSTITUTIONAL STYLE ADDENDUM -----"""


def render_style_block(addendum: str = "") -> str:
    """Return the house style block, optionally with an institution addendum.

    The addendum is appended, never merged, so the base rules stay legible and
    an institution cannot silently delete one.
    """
    addendum = (addendum or "").strip()
    if not addendum:
        return STYLE_BLOCK
    return STYLE_BLOCK + _ADDENDUM_TEMPLATE.format(addendum=addendum)


def style_version(addendum: str = "") -> str:
    """The value recorded on ``llm_calls.house_style_version``.

    ``"v1"`` with no addendum, ``"v1+<sha8>"`` with one — so an audit row
    distinguishes two institutions' registers without storing either one's
    text. The hash is over the stripped addendum, matching what
    :func:`render_style_block` actually injects.
    """
    addendum = (addendum or "").strip()
    if not addendum:
        return STYLE_VERSION
    digest = hashlib.sha256(addendum.encode("utf-8")).hexdigest()[:8]
    return f"{STYLE_VERSION}+{digest}"
