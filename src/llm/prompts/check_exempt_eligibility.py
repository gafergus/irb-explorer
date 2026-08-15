"""Stage 4 review check — exempt category eligibility (45 CFR 46.104).

Unlike the eight § 46.111 checks, no D1 SME "where to look" line exists for
this pathway-eligibility check; the WHERE_TO_LOOK below is an ENGINEERING
DRAFT. The SME's final answer packet (2026-08-15) closed the ask cycle
without amending it, so it stands as written.
# OPEN: exempt_eligibility 'where to look' is engineering-drafted, not D1,
# and the SME ask cycle closed without it being reviewed.

The runtime injects the pinned § 46.104 text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_exempt_eligibility"
PROMPT_VERSION = "v4"
CHECK_ID = "exempt_eligibility"
# v2 (2026-08-02): added § 46.111(a)(8).
# v4 (2026-08-15): removed it again — SME ask 1.1 Q3 split limited IRB review
# into its own `limited_irb_review` check, which now owns (a)(7)/(a)(8) and
# routes for exempt submissions alongside this one. This check is back to the
# single question it names: does the research fit an enumerated category?
CITATION_IDS = ["45_CFR_46.104"]

CHECK_LABEL = "Exempt category eligibility"

CRITERION = (
    "Eligibility for one of the exempt categories enumerated under "
    "§ 46.104. Whether a claimed category additionally triggers limited IRB "
    "review is a separate check and is not your question here."
)

# Engineering draft — not D1 SME guidance. See module docstring.
WHERE_TO_LOOK = (
    "Whether the research fits an enumerated exempt category and meets that "
    "category's stated conditions — the procedures, the population, the data "
    "sources, and whether information is recorded identifiably."
)

DO_NOT_FLAG = (
    "- A study can fit an exempt category and still be a poor protocol. "
    "This check asks only whether the category fits; deficiencies against "
    "the § 46.111 approval criteria belong to those checks and will be "
    "raised there.\n"
    "- The limited-IRB-review elements are not your question. A category "
    "that triggers limited IRB review is still an eligible exempt category."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
    do_not_flag=DO_NOT_FLAG,
)

render_user_prompt = check_shared.render_user_prompt
