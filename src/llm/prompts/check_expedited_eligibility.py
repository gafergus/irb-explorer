"""Stage 4 review check — expedited review eligibility (45 CFR 46.110).

engineering v1 — D1 'where to look' guidance is SME-approved
(Rossano/Scotti, 2026-06-08, 'Agree with Melissa's additions'); the D1
Q4 false-positive guidance ANSWERED 2026-08-15 (SME final answer packet,
ask 2.2) and encoded in DO_NOT_FLAG below. The SME answered generally, for
any IRB, on explicit request — so it ships here in the product prompt rather
than in an institution addendum.

# OPEN: expedited-review categories list (1998 FR notice) not yet in the
# pinned corpus — until ingested the model cannot verify category
# membership, so the SYSTEM caps confidence at medium when eligibility
# turns on category membership.

The runtime injects the pinned § 46.110 text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_expedited_eligibility"
PROMPT_VERSION = "v3"
CHECK_ID = "expedited_eligibility"
CITATION_IDS = ["45_CFR_46.110"]

CHECK_LABEL = "Expedited review eligibility"

CRITERION = (
    "Eligibility for expedited review under § 46.110: research presents no "
    "more than minimal risk and falls within an OHRP-published expedited "
    "category."
)

WHERE_TO_LOOK = (
    "Whether the research is no more than minimal risk and falls within a "
    "published expedited category."
)

# Categories caveat — mirrors the triage prompt. Appended after the shared
# skeleton because the pinned corpus does not yet carry the OHRP category
# list (see module-level OPEN marker).
_CATEGORIES_CAVEAT = """
----- EXPEDITED CATEGORY CAVEAT -----

The OHRP-published expedited category list is not included in the provided
regulation text. When eligibility turns on category membership, say so in
reasoning and cap confidence at medium.
"""

DO_NOT_FLAG = (
    "- Eligibility for expedited review is a pathway question, not a "
    "quality one. A study that fits an expedited category can still have "
    "deficiencies against the § 46.111 criteria — those belong to the "
    "criteria checks, which run on this submission too, and will be raised "
    "there. Do not fail this check for them.\n"
    "- 'Minimal risk' means the probability and magnitude of harm are no "
    "greater than those ordinarily encountered in daily life or in routine "
    "physical or psychological examinations. Judge against that standard, "
    "not against whether the study feels consequential."
)

SYSTEM = (
    check_shared.build_system(
        check_label=CHECK_LABEL,
        criterion=CRITERION,
        where_to_look=WHERE_TO_LOOK,
        do_not_flag=DO_NOT_FLAG,
    )
    + _CATEGORIES_CAVEAT
)

render_user_prompt = check_shared.render_user_prompt
