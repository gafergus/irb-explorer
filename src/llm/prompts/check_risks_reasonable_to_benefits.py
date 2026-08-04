"""Stage 4 review check — risks reasonable to benefits (45 CFR 46.111(a)(2)).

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

PROMPT_ID = "check_risks_reasonable_to_benefits"
PROMPT_VERSION = "v3"
CHECK_ID = "risks_reasonable_to_benefits"
CITATION_IDS = ["45_CFR_46.111(a)(2)"]

CHECK_LABEL = "Risks are reasonable in relation to anticipated benefits"

# v2 (2026-08-02): restored the two limiting sentences of § 46.111(a)(2)
# verbatim. v1 stated only the first sentence, so the criterion the model
# was told to apply omitted BOTH scoping rules the regulation imposes —
# the standard-of-care exclusion and the long-range-effects exclusion.
# Those two clauses are what keep the check from flagging therapy risks a
# subject would face regardless of participation. SME-reported gap.
CRITERION = (
    "Risks to subjects are reasonable in relation to anticipated benefits, "
    "if any, to subjects, and the importance of the knowledge that may "
    "reasonably be expected to result. In evaluating risks and benefits, "
    "the IRB should consider only those risks and benefits that may result "
    "from the research (as distinguished from risks and benefits of "
    "therapies subjects would receive even if not participating in the "
    "research). The IRB should not consider possible long-range effects of "
    "applying knowledge gained in the research (e.g., the possible effects "
    "of the research on public policy) as among those research risks that "
    "fall within the purview of its responsibility."
)

WHERE_TO_LOOK = (
    "Protocol sections regarding risks and benefits (and vulnerable "
    "populations). Aims and objectives are also a good place to get "
    "information."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
)

render_user_prompt = check_shared.render_user_prompt
