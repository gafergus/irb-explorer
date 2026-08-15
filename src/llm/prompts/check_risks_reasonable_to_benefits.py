"""Stage 4 review check — risks reasonable to benefits (45 CFR 46.111(a)(2)).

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

PROMPT_ID = "check_risks_reasonable_to_benefits"
PROMPT_VERSION = "v4"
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

# SME ask 2.2 Q2 (2026-08-15): "If information about the benefits of the study
# is missing, it could appear that the study fails this criterion." The
# standard-of-care exclusion is the other dominant false positive here and is
# carried by the criterion text above (restored 2026-08-02).
DO_NOT_FLAG = (
    "- Missing benefit information is not, by itself, a failure of this "
    "criterion. A protocol that does not spell out anticipated benefits has "
    "an incomplete description, not necessarily an unfavourable risk/benefit "
    "balance. If you cannot weigh the balance because the benefits are "
    "undescribed, say that in reasoning and lower confidence rather than "
    "concluding the criterion fails.\n"
    "- Risks of therapies a subject would receive anyway are outside this "
    "criterion. Weigh only the incremental risk the research adds.\n"
    "- Long-range effects of applying the knowledge gained (policy "
    "consequences, downstream societal effects) are outside the IRB's "
    "purview here. Do not count them as research risks."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
    do_not_flag=DO_NOT_FLAG,
)

render_user_prompt = check_shared.render_user_prompt
