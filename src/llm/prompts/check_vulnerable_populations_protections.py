"""Stage 4 review check — vulnerable-population safeguards (45 CFR 46.111(b)).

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

PROMPT_ID = "check_vulnerable_populations_protections"
PROMPT_VERSION = "v2"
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

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
)

render_user_prompt = check_shared.render_user_prompt
