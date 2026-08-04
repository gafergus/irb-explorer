"""Stage 4 review check — equitable selection (45 CFR 46.111(a)(3)).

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
