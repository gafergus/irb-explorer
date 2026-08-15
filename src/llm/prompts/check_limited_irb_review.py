"""Stage 4 review check — limited IRB review (45 CFR 46.111(a)(7)/(a)(8)).

NEW 2026-08-15 — SME final answer packet (MR edits 08.15.26), ask 1.1 Q3.
The SME asked for limited IRB review to stand as its own check rather than
live as a clause inside `exempt_eligibility`, and gave the trigger rule
verbatim:

    "The tool needs to understand when a limited IRB review would be
    triggered. ... essentially, the only time our tool needs to evaluate for
    whether limited IRB review is required is when the study meets one of the
    exempt categories outlined in the FAQ. If the study is non-exempt, it
    should never be considered. For studies in which limited IRB review is
    required, and the elements necessary to satisfy that review are not
    present in the submission, it would be a major finding. When limited IRB
    review is not required, there is no need to check for this."

Two consequences are wired into code, not prose: this check routes for
`exempt` and only for `exempt` (see `review/routing.py`), and "required but
its elements are absent" is a `fail_major` — stated in the rubric below.

# OPEN: the SME also named an OHRP FAQ as the authority on WHEN limited IRB
# review is triggered (the draft-guidance FAQ on limited IRB review and
# related exemptions). It is registered in `scripts/fetch_ohrp_guidance.py`
# as `OHRP_GUIDANCE_limited_irb_review_faq` but is NOT yet pinned: hhs.gov
# returns 403 to this network, so no operator run has landed the file. Until
# it does, this check works from the pinned CFR text alone — § 46.104 names
# every triggering category and § 46.111(a)(7)/(a)(8) state every
# determination, so nothing regulatory is missing; the FAQ adds OHRP's
# worked examples. Add the ID to CITATION_IDS below once the file exists.

The runtime injects the pinned regulatory text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_limited_irb_review"
PROMPT_VERSION = "v1"
CHECK_ID = "limited_irb_review"
CITATION_IDS = [
    "45_CFR_46.104",
    "45_CFR_46.111(a)(7)",
    "45_CFR_46.111(a)(8)",
    "45_CFR_46.116",
    "45_CFR_46.117",
]

CHECK_LABEL = "Limited IRB review"

CRITERION = (
    "Whether this exempt research requires limited IRB review and, if it "
    "does, whether the submission contains what the IRB needs to make the "
    "required determinations. Four exempt categories trigger limited IRB "
    "review: § 46.104(d)(2)(iii) and § 46.104(d)(3)(i)(C) (identifiable "
    "recorded information) and § 46.104(d)(8)(iii) (secondary research under "
    "broad consent) each require the § 46.111(a)(7) privacy/confidentiality "
    "determination — and (d)(8) additionally requires a determination that "
    "the research is within the scope of the broad consent. § 46.104(d)(7) "
    "(storage or maintenance for secondary research under broad consent) "
    "requires the three § 46.111(a)(8) determinations INSTEAD of the "
    "(a)(1)-(7) criteria: that broad consent was obtained per "
    "§ 46.116(a)(1)-(4), (a)(6) and (d); that it was documented or "
    "documentation waived per § 46.117; and that if the way the information "
    "or biospecimens are stored or maintained is changed for research "
    "purposes, there are adequate privacy and confidentiality provisions."
)

WHERE_TO_LOOK = (
    "First, the exempt category the submission claims — the category alone "
    "determines whether limited IRB review is in play. Then, only if it is: "
    "the data-management and confidentiality sections for the (a)(7) "
    "determination; the broad-consent document, its elements and its "
    "documentation for the (a)(8) determinations; and for § 46.104(d)(8), "
    "whether the proposed research falls inside the scope of the broad "
    "consent the subjects actually gave."
)

DO_NOT_FLAG = (
    "- The submission claims an exempt category that does NOT trigger "
    "limited IRB review. Most do not. Return 'not_applicable' — do not "
    "manufacture a limited-review requirement to have something to say.\n"
    "- Under § 46.104(d)(7), the (a)(8) determinations REPLACE the "
    "(a)(1)-(7) criteria. Do not fail this check because the submission "
    "does not satisfy criteria the regulation excuses.\n"
    "- Broad consent that omits an element of § 46.116(b) or (c) is not "
    "thereby deficient: § 46.116(d) states its own element list, and that "
    "is the list broad consent must meet."
)

# The one severity rule the SME stated explicitly for this check.
_SEVERITY_NOTE = (
    "\n\nSeverity for this check, stated by the SME: where limited IRB "
    "review IS required and the elements needed to satisfy it are not "
    "present in the submission, that is 'fail_major'. Where limited IRB "
    "review is not required, return 'not_applicable'."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION + _SEVERITY_NOTE,
    where_to_look=WHERE_TO_LOOK,
    do_not_flag=DO_NOT_FLAG,
)

render_user_prompt = check_shared.render_user_prompt
