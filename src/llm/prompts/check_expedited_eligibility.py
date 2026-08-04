"""Stage 4 review check — expedited review eligibility (45 CFR 46.110).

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
PROMPT_VERSION = "v2"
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

SYSTEM = (
    check_shared.build_system(
        check_label=CHECK_LABEL,
        criterion=CRITERION,
        where_to_look=WHERE_TO_LOOK,
    )
    + _CATEGORIES_CAVEAT
)

render_user_prompt = check_shared.render_user_prompt
