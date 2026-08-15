"""Stage 4 review check — data monitoring (45 CFR 46.111(a)(6)).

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

PROMPT_ID = "check_data_monitoring"
PROMPT_VERSION = "v3"
CHECK_ID = "data_monitoring"
CITATION_IDS = ["45_CFR_46.111(a)(6)"]

CHECK_LABEL = "Adequate provision for monitoring data to ensure subject safety"

CRITERION = (
    "When appropriate, the research plan makes adequate provision for "
    "monitoring the data collected to ensure the safety of subjects."
)

WHERE_TO_LOOK = (
    "The 'data and safety monitoring' section in the protocol, or a "
    "similarly titled section. This depends on the overall risk of the "
    "study: a minimal-risk chart review will have a very brief, "
    "protocol-embedded section; a greater-than-minimal-risk clinical trial "
    "will often have a standalone document describing the data and safety "
    "monitoring functions (e.g. DSMB charter, DSMP). Note: for certain "
    "FDA-regulated studies (IND/IDE/Abbreviated IDE) a clinical monitor "
    "must be identified."
)

# SME ask 2.2 Q6 (2026-08-15): "It may appear that an investigator
# self-managing this process would not meet this criterion, but that may well
# be appropriate for a minimal risk study."
DO_NOT_FLAG = (
    "- Investigator-managed monitoring is not a deficiency in itself. For a "
    "minimal-risk study, the investigator monitoring their own data is "
    "often exactly the right provision. A DSMB is not required at every "
    "risk level, and its absence is not a finding.\n"
    "- Scale the expectation to the risk of the study. Ask whether the "
    "monitoring described is adequate for THIS study's risk, not whether it "
    "matches the most elaborate arrangement available.\n"
    "- The criterion reads 'when appropriate'. Where monitoring is not "
    "appropriate to the design at all — a one-time anonymous survey, say — "
    "return 'not_applicable' rather than 'fail_minor'."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
    do_not_flag=DO_NOT_FLAG,
)

render_user_prompt = check_shared.render_user_prompt
