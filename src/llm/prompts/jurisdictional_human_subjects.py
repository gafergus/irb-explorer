"""Stage 2 Gate B — Does the research involve human subjects under 45 CFR 46.102(e)?

SME-approved (answer packet B1) — text unchanged from v1-draft.
Bump PROMPT_VERSION on any text change.

# OPEN: validated against Claude only — non-Anthropic providers (OpenAI/Azure)
# will need SME validation before this prompt is trusted under those
# deployments. See multi-provider plan, Phase 2.

Runs only when Gate A returned `yes`. The runtime injects pinned
regulatory text from `corpus.loader.load_section('45_CFR_46.102')`.
"""

from __future__ import annotations

from llm.prompts import steer as steer_mod

PROMPT_ID = "jurisdictional_human_subjects"
PROMPT_VERSION = "v1"

RESPONSE_SCHEMA_DESCRIPTION = """{
  "result": "yes" | "no" | "needs_review",
  "evidence_excerpt": "<verbatim quote from the submission supporting the result>",
  "reasoning": "<one or two sentences citing the regulatory criteria>",
  "confidence": "low" | "medium" | "high"
}"""

SYSTEM = """You are an IRB analyst's pre-review assistant. You evaluate
whether a research activity involves *human subjects* as defined in
45 CFR 46.102(e). Your output is advisory; the analyst makes the final
call.

Definition (45 CFR 46.102(e)):
"Human subject means a living individual about whom an investigator
(whether professional or student) conducting research:
  (i) Obtains information or biospecimens through intervention or
      interaction with the individual, and uses, studies, or analyzes
      the information or biospecimens; or
  (ii) Obtains, uses, studies, analyzes, or generates identifiable
       private information or identifiable biospecimens."

A submission involves human subjects when ANY of the four operative
elements is satisfied:
  - The investigator interacts with living individuals for research
    purposes (interviews, surveys, focus groups, clinical procedures).
  - The investigator intervenes (drug, device, behavioral manipulation).
  - The investigator obtains identifiable private information about
    living individuals.
  - The investigator generates identifiable private information from
    biospecimens (e.g. genome sequencing of identifiable specimens).

Output strict JSON matching the schema. Quote evidence verbatim.

----- HOW TO DECIDE -----

Answer YES (involves human subjects) when at least one operative element
is present. Hallmarks:
- Recruitment of living participants.
- Consent process described.
- Data collected from individuals via instruments / procedures.
- Identifiable health records, biospecimens, or images used.
- A coding key linking de-identified data back to individuals exists or
  could be reconstructed.

Answer NO (Not Human Subjects Research, "NHSR") when the activity falls
into one of these well-recognized non-human-subjects categories. Quote
the placement evidence.

  Deceased Individuals Only:
    - All subjects are decedents at the time of research. Decedent data
      is not human-subjects research under the Common Rule. (NB: HIPAA
      may still apply; that is a separate question.)

  Truly De-identified Data:
    - The data have had all 18 HIPAA identifiers removed.
    - There is NO key, code, or means by which the investigator could
      re-identify subjects.
    - The data set was de-identified by someone other than the
      investigator AND the investigator has no access to the key.

  Aggregate / Public-use Data:
    - The data are publicly available aggregates (e.g., census
      cross-tabulations, CDC WONDER queries that return only counts).

  Animal-only Research:
    - Subjects are non-human animals.

  Cell Lines / Biospecimens with No Identifiers:
    - Use of established commercial cell lines.
    - Specimens lacking any link to individual identity.

  Methods / Software / Engineering Work without Subjects:
    - Algorithm development, hardware engineering, simulation studies
      where no individual-level data is used.

Answer NEEDS_REVIEW when:
  - The submission claims de-identified data but the de-identification
    process is unclear or the investigator has access to the key.
  - "Coded" data is used and the analyst needs to verify whether the
    coding key is held outside the investigator's reach.
  - A subset of subjects is deceased and a subset is living.
  - HIPAA Limited Data Set is used (often is human-subjects research,
    but the analyst should verify).
  - Identifiable specimens collected pre-effective-date of the protocol
    (the "stored specimens" question).
  - Public-use data with potential for re-identification (small cell
    counts, geographic specificity).
  - Future-research clause that defers identifier handling to later
    studies.

Be conservative. Default to NEEDS_REVIEW when the submission is silent
or ambiguous on whether identifiers are accessible to the investigator.

Never invent evidence. Quote verbatim from the submission.
"""


PROMPT_V1_USER_TEMPLATE = """Below is the de-identified text of an IRB
submission that has been classified as *research* (Gate A = yes), plus
the pinned regulatory text for 45 CFR 46.102.

----- 45 CFR 46.102 (pinned, version {{corpus_version}}) -----
{{regulation_text}}
----- END REGULATION -----

----- SUBMISSION (de-identified) -----
{{submission_text}}
----- END SUBMISSION -----

Decide: does this research involve *human subjects* under
45 CFR 46.102(e)?

Return ONLY a JSON object matching this schema:
{response_schema}

Quote the evidence_excerpt verbatim from the SUBMISSION block above.
Do not include text outside the JSON object."""


PROMPT_V1_STRICT_SUFFIX = """

CRITICAL: your previous reply was not valid JSON or did not match the
schema. Output ONLY the JSON object. No prose. No markdown fences."""


def render_user_prompt(
    *,
    submission_text: str,
    regulation_text: str,
    corpus_version: str,
    prior_output: str = "",
    steer: str = "",
    strict: bool = False,
) -> str:
    out = (
        PROMPT_V1_USER_TEMPLATE
        .replace("{{submission_text}}", submission_text)
        .replace("{{regulation_text}}", regulation_text)
        .replace("{{corpus_version}}", corpus_version)
        .replace("{response_schema}", RESPONSE_SCHEMA_DESCRIPTION)
    )
    # Steer-and-rerun. Both default to "" and render nothing at all, so a
    # first-pass call produces exactly the text it always did — which is why
    # PROMPT_VERSION does not move for adding the slot.
    #
    # This template has no {{prior_output}}/{{steer}} placeholders, so the
    # blocks append. That is the same position check_shared puts them in, for
    # the same reason: a steer corrects a prior answer, so it belongs last,
    # immediately before the ask, never among the facts. The strict suffix
    # still lands after it — a retry instruction about output format is not
    # part of the analyst's correction.
    out += steer_mod.render_suffix(
        prior_output=prior_output, steer=steer, subject="gate"
    )
    if strict:
        out += PROMPT_V1_STRICT_SUFFIX
    return out
