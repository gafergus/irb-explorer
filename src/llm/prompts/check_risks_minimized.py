"""Stage 4 review check — risks minimized (45 CFR 46.111(a)(1)).

engineering v1 — D1 'where to look' guidance is SME-approved
(Rossano/Scotti, 2026-06-08, 'Agree with Melissa's additions'); the D1
Q4 false-positives guidance is pending and will land as a PROMPT_VERSION
bump. # OPEN: SME asks D1 Q4 (false-positive guidance).
#
# NOTE, so the mechanism does not quietly close the ask: an institution can
# now publish local calibration examples that land in the
# `institution_examples` slot of the shared user prompt (src/learning/).
# That is layer (a) — local only. D1 Q4 is layer (b) and must still land HERE
# as a PROMPT_VERSION bump, so every institution benefits. If each site
# reinvents false-positive guidance through the example mechanism, the shipped
# product never improves and this ask dies unanswered.

The runtime injects the pinned regulatory text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_risks_minimized"
PROMPT_VERSION = "v3"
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

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
)

render_user_prompt = check_shared.render_user_prompt
