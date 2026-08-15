"""Stage 4 review check — privacy & confidentiality (45 CFR 46.111(a)(7)).

engineering v1 — D1 'where to look' guidance is SME-approved
(Rossano/Scotti, 2026-06-08, 'Agree with Melissa's additions'); the D1
Q4 false-positive guidance ANSWERED 2026-08-15 (SME final answer packet,
ask 2.2) and encoded in DO_NOT_FLAG below. The SME answered generally, for
any IRB, on explicit request — so it ships here in the product prompt rather
than in an institution addendum.

The runtime injects the pinned regulatory text per CITATION_IDS via
`corpus.loader`; this module never embeds regulation text.
"""

from __future__ import annotations

from . import check_shared

PROMPT_ID = "check_privacy_confidentiality"
PROMPT_VERSION = "v3"
CHECK_ID = "privacy_confidentiality"
CITATION_IDS = ["45_CFR_46.111(a)(7)"]

CHECK_LABEL = "Adequate provisions to protect privacy and maintain confidentiality"

CRITERION = (
    "When appropriate, there are adequate provisions to protect the "
    "privacy of subjects and to maintain the confidentiality of data."
)

WHERE_TO_LOOK = (
    "Privacy and confidentiality sections in the protocol. Ensure "
    "'privacy' refers to people (the setting in which the "
    "research/consent process takes place) while 'confidentiality' refers "
    "to data (how study records are kept safe and secure). Consider "
    "whether a HIPAA Authorization is present/needed."
)

# SME ask 2.2 Q7 (2026-08-15), verbatim: "An incorrect understanding of
# privacy vs confidentiality could make it appear as if a study does not meet
# the criterion. However, if the tool remembers that privacy is for people
# (i.e. where consent is taking place, in a private location) and
# confidentiality is for data (how secure are study records), this wont
# happen."
DO_NOT_FLAG = (
    "- Privacy and confidentiality are two different things and this "
    "criterion covers both. PRIVACY is about people — where the research "
    "and the consent conversation take place, whether the setting is "
    "private, who can see or overhear a subject participating. "
    "CONFIDENTIALITY is about data — how study records are stored, who can "
    "access them, how identifiers are handled.\n"
    "- Do not fail one for the absence of the other. A protocol with "
    "thorough data-security provisions has not failed on privacy, and a "
    "protocol describing a private consent setting has not failed on "
    "confidentiality. Name which of the two is deficient when you flag.\n"
    "- Conflating the two is the dominant false positive on this criterion."
)

SYSTEM = check_shared.build_system(
    check_label=CHECK_LABEL,
    criterion=CRITERION,
    where_to_look=WHERE_TO_LOOK,
    do_not_flag=DO_NOT_FLAG,
)

render_user_prompt = check_shared.render_user_prompt
