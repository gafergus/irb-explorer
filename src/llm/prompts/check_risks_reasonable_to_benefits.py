"""Stage 4 review check — risks reasonable to benefits (45 CFR 46.111(a)(2)).

engineering v1 — D1 'where to look' guidance is SME-approved
(Rossano/Scotti, 2026-06-08, 'Agree with Melissa's additions'); the D1
Q4 false-positives guidance is pending and will land as a PROMPT_VERSION
bump. # OPEN: SME asks D1 Q4 (false-positive guidance).

The runtime injects the pinned regulatory text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_risks_reasonable_to_benefits"
PROMPT_VERSION = "v1"
CHECK_ID = "risks_reasonable_to_benefits"
CITATION_IDS = ["45_CFR_46.111(a)(2)"]

CHECK_LABEL = "Risks are reasonable in relation to anticipated benefits"

CRITERION = (
    "Risks to subjects are reasonable in relation to anticipated benefits "
    "to subjects, if any, and the importance of the knowledge that may "
    "reasonably be expected to result."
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
