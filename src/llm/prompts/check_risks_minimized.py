"""Stage 4 review check — risks minimized (45 CFR 46.111(a)(1)).

engineering v1 — D1 'where to look' guidance is SME-approved
(Rossano/Scotti, 2026-06-08, 'Agree with Melissa's additions'); the D1
Q4 false-positive guidance ANSWERED 2026-08-15 (SME final answer packet,
ask 2.2) and encoded in DO_NOT_FLAG below. The SME answered generally, for
any IRB, on explicit request — so it ships here in the product prompt rather
than in an institution addendum.

The runtime injects the pinned regulatory text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_risks_minimized"
PROMPT_VERSION = "v4"
CHECK_ID = "risks_minimized"
# v2 (2026-08-02): dropped the stray "45_CFR_46.111(a)(2)". (a)(2) is the
# risk/benefit criterion and belongs to `risks_reasonable_to_benefits`;
# this check covers (a)(1) only. Every other check maps 1:1 to its own
# subsection. Side effect of the fix: because subsection IDs resolve to
# the parent section file, citing both injected the full § 46.111 text
# TWICE into the user prompt. Now once.
CITATION_IDS = ["45_CFR_46.111(a)(1)"]

CHECK_LABEL = "Risks to subjects are minimized"

# Verbatim § 46.111(a)(1), including the (i)/(ii) prongs.
CRITERION = (
    "Risks to subjects are minimized: (i) By using procedures that are "
    "consistent with sound research design and that do not unnecessarily "
    "expose subjects to risk, and (ii) Whenever appropriate, by using "
    "procedures already being performed on the subjects for diagnostic or "
    "treatment purposes."
)

WHERE_TO_LOOK = (
    "Protocol sections regarding research procedures, standard of care, "
    "and description of subject population (eligibility criteria), drug "
    "label, IB, device IFU, etc."
)

# SME ask 2.2 Q1 (2026-08-15), verbatim: "A protocol may not explicitly state
# HOW they plan to minimize risks, so the tool needs to be able to read into
# things a bit. For example, a blood draw conducted by a qualified
# professional is generally minimal risk and should be treated as such,
# without the specific need for the investigator to state how they're
# minimizing risk of a blood draw."
DO_NOT_FLAG = (
    "- Silence is not a failure. A protocol need not state HOW it minimizes "
    "risk for every procedure. Read the procedures for what they are: a "
    "blood draw performed by a qualified professional is minimal risk and "
    "is to be treated as such, with no explicit minimisation statement "
    "required. The same holds for other routine, competently-performed "
    "clinical procedures.\n"
    "- Flag this criterion when a procedure carries risk the design does "
    "not address, or when a less risky procedure would answer the same "
    "research question — not merely because the word 'minimize' is absent."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
    do_not_flag=DO_NOT_FLAG,
)

render_user_prompt = check_shared.render_user_prompt
