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
PROMPT_VERSION = "v3"
CHECK_ID = "exempt_eligibility"
# v2 (2026-08-02): added § 46.111(a)(8). v1 claimed to cover "any required
# limited IRB review elements" but cited only § 46.104, so the (a)(8)
# criteria set — the one place the regulation REPLACES the (a)(1)-(7)
# determinations rather than supplementing them — was never injected.
CITATION_IDS = ["45_CFR_46.104", "45_CFR_46.111(a)(8)"]

CHECK_LABEL = "Exempt category eligibility"

CRITERION = (
    "Eligibility for one of the exempt categories under § 46.104. Where the "
    "category requires limited IRB review, § 46.111(a)(8) governs: for "
    "limited IRB review under § 46.104(d)(7) the IRB does NOT make the "
    "§ 46.111(a)(1)-(7) determinations, and instead determines that (i) "
    "broad consent for storage, maintenance, and secondary research use of "
    "identifiable private information or identifiable biospecimens is "
    "obtained in accordance with § 46.116(a)(1)-(4), (a)(6), and (d); (ii) "
    "broad consent is appropriately documented or waiver of documentation "
    "is appropriate under § 46.117; and (iii) if the way the identifiable "
    "private information or biospecimens are stored or maintained is "
    "changed for research purposes, there are adequate provisions to "
    "protect privacy and maintain confidentiality."
)

# Engineering draft — not D1 SME guidance. See module docstring.
WHERE_TO_LOOK = (
    "Whether the research fits an enumerated exempt category and meets "
    "that category's conditions; whether limited IRB review elements "
    "(privacy/confidentiality protections) apply. Where the category "
    "triggers limited IRB review, apply the § 46.111(a)(8) determinations "
    "INSTEAD OF the (a)(1)-(7) criteria — do not fail this check because "
    "the submission does not satisfy criteria the regulation excuses."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
)

render_user_prompt = check_shared.render_user_prompt
