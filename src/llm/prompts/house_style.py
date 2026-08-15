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
vocabulary** only. Stipulation *conventions* live in
``src/letters/stipulation_conventions.py``, which was answered by the SME in
ask 2.1 (2026-08-15). If this file starts describing how a stipulation should
be phrased, it is speaking over the SME's own exemplars.

Provenance, stated honestly (SME final answer packet, 2026-08-15):

- **The vocabulary decisions below ARE the SME's.** Ask 3.4 settled six of
  them by name: "subject" not "participant"; "convened" not "full board";
  "low risk" is not a determination but is legitimate description;
  "stipulation" is the word the investigator reads; "the Board determined".
  Those are encoded here and mirrored in ``src/style/vocabulary.py``.
- **The register guidance is still ENGINEERING'S.** Ask 3.2 (HV1) sent the
  block out for line-by-line review and came back "1-5: I have no idea what
  these items are referring to" — the attachment never reached the SME. Ask
  3.1 (HV2) asked for prose exemplars and came back "WILL ADD LATER"; nothing
  followed. The ask cycle has now closed, so this is final-by-default rather
  than final-by-approval, and the distinction is worth keeping visible.

The nearest thing to a register specification this product has is the four
verbatim stipulations in ``letters/stipulation_conventions.SME_EXEMPLARS``,
which are pinned as the golden register baseline in ``evals/letters/``. When
in doubt about how a sentence should read, read those.
"""

from __future__ import annotations

import hashlib

PROMPT_ID = "house_style"

#: Bump on ANY change to STYLE_BLOCK. Recorded on ``llm_calls.house_style_version``
#: so an audit row identifies the register in force when the prose was produced.
STYLE_VERSION = "v2"


STYLE_BLOCK = """----- HOUSE STYLE -----

Write as an IRB analyst writes: plainly, in the vocabulary of the
regulations, to a researcher who must act on what you say.

Vocabulary (these are terms of art, not preferences):

- Risk determinations have exactly two levels:
  "minimal risk" and "greater than minimal risk".
  Never write "no risk" or "high risk" — neither is a category under
  45 CFR 46. "Low risk" is not a determination either, but an investigator
  may describe their own study that way; when you are quoting them, quote
  them.
- Review pathways are "exempt", "expedited", and "convened". "Convened" is
  the term — "full board" is internal shorthand and does not belong in a
  letter.
- The reporting category is "reportable new information" (RNI). Do not
  write "adverse event"; that is FDA/ICH safety-reporting vocabulary and
  means something narrower.
- People enrolled in research are "subjects". That is the term 45 CFR 46
  uses and the term this office uses. Not "participants", never "users".
- What the investigator reads is a "stipulation". "Finding", "deficiency"
  and "contingency" are internal vocabulary — correct in the console,
  wrong in a letter.
- The Board determines, finds, and requires — write "the Board determined".
  Not "we determined"; first-person plural is not used to an investigator.
  Software determines nothing: never write that a system, model, or tool
  determined or concluded anything.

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

    ``"v2"`` with no addendum, ``"v2+<sha8>"`` with one — so an audit row
    distinguishes two institutions' registers without storing either one's
    text. The hash is over the stripped addendum, matching what
    :func:`render_style_block` actually injects.
    """
    addendum = (addendum or "").strip()
    if not addendum:
        return STYLE_VERSION
    digest = hashlib.sha256(addendum.encode("utf-8")).hexdigest()[:8]
    return f"{STYLE_VERSION}+{digest}"
