"""Stage 4 review check — risks minimized (45 CFR 46.111(a)(1)).

engineering v1 — D1 'where to look' guidance is SME-approved
(Rossano/Scotti, 2026-06-08, 'Agree with Melissa's additions'); the D1
Q4 false-positives guidance is pending and will land as a PROMPT_VERSION
bump. # OPEN: SME asks D1 Q4 (false-positive guidance).

The runtime injects the pinned regulatory text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_risks_minimized"
PROMPT_VERSION = "v1"
CHECK_ID = "risks_minimized"
CITATION_IDS = ["45_CFR_46.111(a)(1)", "45_CFR_46.111(a)(2)"]

CHECK_LABEL = "Risks to subjects are minimized"

CRITERION = (
    "Risks to subjects are minimized by using procedures consistent with "
    "sound research design and that do not unnecessarily expose subjects "
    "to risk, and by using procedures already being performed for "
    "diagnostic or treatment purposes when appropriate."
)

WHERE_TO_LOOK = (
    "Protocol sections regarding research procedures, standard of care, "
    "and description of subject population (eligibility criteria), drug "
    "label, IB, device IFU, etc."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
)

render_user_prompt = check_shared.render_user_prompt
