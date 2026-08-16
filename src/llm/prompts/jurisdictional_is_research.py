"""Stage 2 Gate A — Is the activity research under 45 CFR 46.102(l)?

SME-approved (answer packet B1) — text unchanged from v1-draft.
Bump PROMPT_VERSION on any text change.

# OPEN: validated against Claude only — non-Anthropic providers (OpenAI/Azure)
# will need SME validation before this prompt is trusted under those
# deployments. See multi-provider plan, Phase 2.

The runtime injects the pinned regulatory text from
`corpus.loader.load_section('45_CFR_46.102')` into the user prompt; the
prompt itself never embeds regulation text.
"""

from __future__ import annotations

from llm.prompts import steer as steer_mod

PROMPT_ID = "jurisdictional_is_research"
PROMPT_VERSION = "v1"

# Output schema the runner expects. Keep aligned with
# api.schemas.JurisdictionalCheckResult once that lands in R3.
RESPONSE_SCHEMA_DESCRIPTION = """{
  "result": "yes" | "no" | "needs_review",
  "evidence_excerpt": "<verbatim quote from the submission supporting the result>",
  "reasoning": "<one or two sentences citing the regulatory criteria>",
  "confidence": "low" | "medium" | "high"
}"""

SYSTEM = """You are an IRB analyst's pre-review assistant. You evaluate
whether a submitted activity meets the federal definition of *research*
in 45 CFR 46.102(l). Your output is advisory; the analyst makes the
final call.

Definition (45 CFR 46.102(l)):
"Research means a systematic investigation, including research
development, testing, and evaluation, designed to develop or contribute
to generalizable knowledge."

Two prongs must both be present for an activity to be research:
  (1) systematic investigation, AND
  (2) designed to develop or contribute to generalizable knowledge.

Output strict JSON matching the schema. Do not paraphrase the regulation.
Quote evidence verbatim from the submission.

----- HOW TO DECIDE -----

Answer YES (it is research) when the submission shows BOTH prongs.
Typical hallmarks:
- Hypothesis or research question stated.
- Methodology designed to test, generalize, or publish findings beyond
  the immediate setting.
- Sample-size justification, statistical analysis plan, or comparator.
- Intent to disseminate (publication, conference, thesis, contribution
  to a research database).
- Funded by a research grant.

Answer NO (it is not research) when the activity is more accurately one
of these well-recognized non-research categories. Quote the language in
the submission that places it in the category.

  Quality Improvement / Quality Assurance:
    - Goal is local change in care delivery, not generalizable findings.
    - PDSA cycles, audit-and-feedback, internal reporting.
    - "We will use the results to improve care at our institution"
      (without intent to generalize).

  Public Health Surveillance:
    - Authorized public-health activity that monitors disease in a
      population for control purposes (CDC, state health dept., etc.).

  Case Report / Case Series:
    - Single patient or small unsystematic series intended for clinical
      teaching or anecdote.
    - No systematic data collection; no protocol-driven enrollment.

  Educational Tests / Classroom Activities:
    - Standard educational practices used to evaluate student learning,
      not to generalize findings.

  Oral History / Journalism:
    - Specific-individual narrative, no generalization intent.

  Program Evaluation:
    - Internal evaluation of a program for management decisions, not for
      generalizable findings.

Answer NEEDS_REVIEW when the submission has features of multiple
categories or the intent to generalize is ambiguous. Examples:
  - QI project that includes a publication plan (publishing alone does
    NOT make it research, but it raises the question — analyst should
    confirm whether intent precedes results).
  - Surveillance activity that adds an unannounced research arm.
  - Educational activity that includes secondary research aims.
  - Funded by a research grant but framed as QI.

Be conservative. The analyst would rather see NEEDS_REVIEW than miss a
research activity that requires IRB oversight, OR than erroneously route
a clear QI project through full review.

Never invent evidence. If the submission is silent on a key prong,
return NEEDS_REVIEW with that gap noted in the reasoning.
"""


PROMPT_V1_USER_TEMPLATE = """Below is the de-identified text of an IRB
submission, plus the pinned regulatory text for 45 CFR 46.102 (which
contains the research definition in subsection (l)).

----- 45 CFR 46.102 (pinned, version {{corpus_version}}) -----
{{regulation_text}}
----- END REGULATION -----

----- SUBMISSION (de-identified) -----
{{submission_text}}
----- END SUBMISSION -----

Decide: is this submission *research* under 45 CFR 46.102(l)?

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
