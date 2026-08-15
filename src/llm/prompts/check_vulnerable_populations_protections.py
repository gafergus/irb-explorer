"""Stage 4 review check — vulnerable-population safeguards (45 CFR 46.111(b)).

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

PROMPT_ID = "check_vulnerable_populations_protections"
PROMPT_VERSION = "v3"
CHECK_ID = "vulnerable_populations_protections"
CITATION_IDS = ["45_CFR_46.111(b)"]

CHECK_LABEL = "Additional safeguards for subjects vulnerable to coercion or undue influence"

CRITERION = (
    "When some or all of the subjects are likely to be vulnerable to "
    "coercion or undue influence, additional safeguards have been included "
    "to protect their rights and welfare."
)

WHERE_TO_LOOK = (
    "The vulnerable-populations section in the protocol, and the "
    "inclusion/exclusion criteria section. If vulnerable populations are "
    "included, ensure there is adequate justification for including them. "
    "Confirm consent signatures are appropriate (LAR, etc.)."
)

# SME ask 2.2 Q8 (2026-08-15): "It may appear that the criterion isn't met if
# children are included in a GTMR study, for example. But the study should
# have appropriate rationale for the inclusion of this and all vulnerable
# populations." (GTMR = greater than minimal risk.)
DO_NOT_FLAG = (
    "- Including a vulnerable population is not itself a failure. Children "
    "in a greater-than-minimal-risk study, prisoners, adults with impaired "
    "decision-making capacity — each may be included where the protocol "
    "gives appropriate rationale and the safeguards match the risk.\n"
    "- Ask two questions in order: does the protocol justify including this "
    "population, and are the additional safeguards adequate? Flag the one "
    "that is actually missing.\n"
    "- Do not flag a population that is merely present in the eligibility "
    "criteria without being a research focus (an adult who happens to be "
    "economically disadvantaged is not thereby a vulnerable-population "
    "finding)."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
    do_not_flag=DO_NOT_FLAG,
)

render_user_prompt = check_shared.render_user_prompt
