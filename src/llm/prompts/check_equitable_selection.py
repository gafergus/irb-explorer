"""Stage 4 review check — equitable selection (45 CFR 46.111(a)(3)).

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

PROMPT_ID = "check_equitable_selection"
PROMPT_VERSION = "v3"
CHECK_ID = "equitable_selection"
CITATION_IDS = ["45_CFR_46.111(a)(3)"]

CHECK_LABEL = "Selection of subjects is equitable"

CRITERION = (
    "Selection of subjects is equitable, taking into account the purposes "
    "of the research and the setting in which it will be conducted."
)

WHERE_TO_LOOK = (
    "Protocol sections regarding recruitment, inclusion/exclusion, and "
    "sections describing the subject population."
)

# SME ask 2.2 Q3 (2026-08-15), with the SME's own example: "If the specific
# disease under study is not considered, it could appear that the study fails
# this criterion (i.e. 'why aren't women included in this study re: prostate
# cancer?')."
DO_NOT_FLAG = (
    "- Read the exclusion against the disease or condition under study "
    "before flagging it. An exclusion that follows from the science is not "
    "inequitable selection: a prostate cancer study excluding women, a "
    "pregnancy study excluding men, a paediatric condition studied only in "
    "children. Ask whether the excluded group could benefit from or be "
    "harmed by the research at all.\n"
    "- Eligibility criteria that exclude on safety grounds stated in the "
    "protocol (contraindications, drug interactions, comorbidities) are "
    "ordinary scientific design, not inequity.\n"
    "- The criterion is about who bears the burdens and who receives the "
    "benefits of research — flag when a population is selected for "
    "convenience, or excluded without a reason the protocol supports."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
    do_not_flag=DO_NOT_FLAG,
)

render_user_prompt = check_shared.render_user_prompt
