"""Stage 4 review check — equitable selection (45 CFR 46.111(a)(3)).

engineering v1 — D1 'where to look' guidance is SME-approved
(SME, 2026-06-08, 'Agree with the additions'); the D1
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
#
# ASKED AND ANSWERED 2026-09-06. Measured behaviour: on a study enrolling
# adults 18-80 with no stated reason for excluding minors -- no age term in the
# exclusion criteria, "pediatric" absent -- this check passes 10 times out of
# 10 at high confidence, and 8 of those 10 cite the age range affirmatively as
# evidence FOR equity. The parser was ruled out: the same document at 29,848
# and 50,625 characters gives the same verdict.
#
# The SME was asked directly: should this check ask whether each eligibility
# boundary carries a stated justification, including one that appears only as
# an enrollment range and never as a written exclusion? **They answered NO.**
#
# So this is intended behaviour, not a gap. An unexplained enrollment range is
# not something this check reports. Note what that implies: VIA flagged this
# same study before a 2026-09 rebuild, and by the SME's standard that earlier
# finding was a false positive -- the regression was toward the wanted answer,
# not away from it. Do not "restore" it.
#
# The institution's own HRPP 8.5.2 states the opposite test almost verbatim
# ("has not provided an appropriate scientific and ethical justification for
# excluding classes of persons who might benefit"). It is retrieved into this
# prompt and correctly ignored: the knowledge base shapes voice, never the
# criterion. An institution that wants that test applied needs it raised as a
# criterion question, not carried in by retrieval.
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
