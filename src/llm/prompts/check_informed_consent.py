"""Stage 4 review check — informed consent (45 CFR 46.111(a)(4), 46.116).

engineering v1 — D1 'where to look' guidance is SME-approved
(Rossano/Scotti, 2026-06-08, 'Agree with Melissa's additions'); the D1
Q4 false-positive guidance ANSWERED 2026-08-15 (SME final answer packet,
ask 2.2) and encoded in DO_NOT_FLAG below. The SME answered generally, for
any IRB, on explicit request — so it ships here in the product prompt rather
than in an institution addendum.

The § 46.116 required-elements list is NOT embedded here — the runtime
injects the pinned regulatory text per CITATION_IDS via `corpus.loader`;
this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_informed_consent"
PROMPT_VERSION = "v3"
CHECK_ID = "informed_consent"
CITATION_IDS = ["45_CFR_46.111(a)(4)", "45_CFR_46.116"]

CHECK_LABEL = "Informed consent will be sought (§ 46.116)"

CRITERION = (
    "Informed consent will be sought from each prospective subject or the "
    "subject's legally authorized representative, in accordance with and "
    "to the extent required by § 46.116."
)

WHERE_TO_LOOK = (
    "The consent document — ensure it includes all required elements. "
    "Additionally review the consent section in the protocol. If a waiver "
    "or alteration of consent is being sought, ensure it is properly "
    "justified."
)

# SME ask 2.2 Q4 (2026-08-15), verbatim: "If waivers are not properly applied
# for, it could appear that the study fails this criterion. Waivers of consent
# must be applied for properly, and the study would not meet the criteria for
# approval if the criteria for the waiver are unmet, when they are needed.
# Once correctly applied for, the waiver itself would satisfy this criterion."
DO_NOT_FLAG = (
    "- A properly applied-for waiver SATISFIES this criterion. Where the "
    "submission requests a waiver or alteration of consent and meets the "
    "waiver criteria, the absence of a signed consent form is not a "
    "deficiency — the waiver is the mechanism the regulation provides.\n"
    "- Flag instead when a waiver is needed and has not been requested, or "
    "has been requested and its criteria are not met on the facts given.\n"
    "- Do not flag a consent form for omitting an element that does not "
    "apply to this study."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
    do_not_flag=DO_NOT_FLAG,
)

render_user_prompt = check_shared.render_user_prompt
