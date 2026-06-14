"""Stage 4 review check — documentation of consent (45 CFR 46.111(a)(5), 46.117).

engineering v1 — D1 'where to look' guidance is SME-approved
(Rossano/Scotti, 2026-06-08, 'Agree with Melissa's additions'); the D1
Q4 false-positives guidance is pending and will land as a PROMPT_VERSION
bump. # OPEN: SME asks D1 Q4 (false-positive guidance).

The § 46.117 documentation rules are NOT embedded here — the runtime
injects the pinned regulatory text per CITATION_IDS via `corpus.loader`;
this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_documentation_of_consent"
PROMPT_VERSION = "v1"
CHECK_ID = "documentation_of_consent"
CITATION_IDS = ["45_CFR_46.111(a)(5)", "45_CFR_46.117"]

CHECK_LABEL = "Informed consent will be appropriately documented or waived (§ 46.117)"

CRITERION = (
    "Informed consent will be appropriately documented or appropriately "
    "waived in accordance with § 46.117."
)

WHERE_TO_LOOK = (
    "Protocol section regarding the consent process. Pay attention to who "
    "is obtaining consent and where consent is being obtained (e.g. "
    "remote, physical location). Look for waiver criteria, and if present, "
    "determine the waiver has been justified."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
)

render_user_prompt = check_shared.render_user_prompt
