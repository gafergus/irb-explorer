"""Stage 4 review check — exempt category eligibility (45 CFR 46.104).

engineering v1 — unlike the eight § 46.111 checks, NO D1 SME 'where to
look' line exists for this pathway-eligibility check; the WHERE_TO_LOOK
below is an ENGINEERING DRAFT (not D1-approved) and will be revisited
with the SME. The D1 Q4 false-positives guidance is likewise pending and
will land as a PROMPT_VERSION bump.
# OPEN: SME asks D1 Q4 (false-positive guidance).
# OPEN: exempt_eligibility 'where to look' is engineering-drafted, not D1.

The runtime injects the pinned § 46.104 text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_exempt_eligibility"
PROMPT_VERSION = "v1"
CHECK_ID = "exempt_eligibility"
CITATION_IDS = ["45_CFR_46.104"]

CHECK_LABEL = "Exempt category eligibility"

CRITERION = (
    "Eligibility for one of the exempt categories under § 46.104, and any "
    "required limited IRB review elements."
)

# Engineering draft — not D1 SME guidance. See module docstring.
WHERE_TO_LOOK = (
    "Whether the research fits an enumerated exempt category and meets "
    "that category's conditions; whether limited IRB review elements "
    "(privacy/confidentiality protections) apply."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
)

render_user_prompt = check_shared.render_user_prompt
