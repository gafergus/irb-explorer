"""Stage 4 review check — equitable selection (45 CFR 46.111(a)(3)).

engineering v1 — D1 'where to look' guidance is SME-approved
(Rossano/Scotti, 2026-06-08, 'Agree with Melissa's additions'); the D1
Q4 false-positives guidance is pending and will land as a PROMPT_VERSION
bump. # OPEN: SME asks D1 Q4 (false-positive guidance).

The runtime injects the pinned regulatory text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_equitable_selection"
PROMPT_VERSION = "v2"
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

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
)

render_user_prompt = check_shared.render_user_prompt
