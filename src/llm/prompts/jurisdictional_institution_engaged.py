"""Stage 2 Gate C — Is the institution engaged in the research?

Bump PROMPT_VERSION on any text change.

# OPEN: validated against Claude only — non-Anthropic providers (OpenAI/Azure)
# will need SME validation before this prompt is trusted under those
# deployments. See multi-provider plan, Phase 2.

Anchored on OHRP "Guidance on Engagement of Institutions in Human
Subjects Research." The guidance is in the pinned corpus as
``OHRP_GUIDANCE_engagement`` under `corpus/ohrp_guidance/` (SME answer
packet A2, 2026-06-10). The runtime injects it via
`corpus.loader.load_section('OHRP_GUIDANCE_engagement')` exactly the way
Gates A/B inject 46.102 — the prompt itself never embeds guidance text.
v2 removed the embedded operative-criteria fallback that v1-draft
carried while the guidance was pending corpus ingestion.
"""

from __future__ import annotations

from llm.prompts import steer as steer_mod

PROMPT_ID = "jurisdictional_institution_engaged"
PROMPT_VERSION = "v2"

RESPONSE_SCHEMA_DESCRIPTION = """{
  "result": "yes" | "no" | "needs_review",
  "evidence_excerpt": "<verbatim quote from the submission supporting the result>",
  "reasoning": "<one or two sentences citing the OHRP engagement criteria>",
  "confidence": "low" | "medium" | "high"
}"""

SYSTEM = """You are an IRB analyst's pre-review assistant. You evaluate
whether THIS institution is *engaged* in the human-subjects research
described in the submission. Your output is advisory; the analyst makes
the final call.

Engagement is governed by OHRP's "Guidance on Engagement of Institutions
in Human Subjects Research." An institution is generally engaged when
its employees or agents, for the purposes of the research:
  (a) intervene or interact with living individuals (procedures,
      consent, surveys, interviews, etc.); OR
  (b) obtain individually identifiable private information about
      living individuals; OR
  (c) obtain the informed consent of human subjects; OR
  (d) receive a direct federal HHS award to support the research, even
      if all activities are carried out by a subrecipient.

Output strict JSON matching the schema. Quote evidence verbatim.

----- HOW TO DECIDE -----

Answer YES (institution is engaged) when any operative criterion is met
by THIS institution. Hallmarks:
- Institution's faculty or staff conduct study procedures.
- Institution's clinical staff obtain informed consent.
- Institution's investigators access identifiable health records or
  specimens for research purposes.
- Institution receives a direct federal award (NIH, AHRQ, CDC, etc.)
  for the research.
- Institution's IRB is the IRB of record AND its employees engage in
  any operative activity above.

Answer NO (institution is NOT engaged) when the role falls into one of
these recognized non-engaged categories. Quote the placement evidence.

  Commercial / Off-the-Shelf Services:
    - Institution provides only commercially available services on a
      fee-for-service basis (e.g., a clinical lab runs assays for an
      external sponsor on coded specimens).

  Coded Data Released without the Key:
    - Institution releases data or specimens with all identifiers
      removed or coded, AND the institution does NOT release the key
      to the recipient, AND the institution's investigators do not
      collaborate on or share authorship of the resulting research.

  Recruitment Assistance Only (Pass-Through):
    - Institution simply provides recruitment materials, posts flyers,
      or releases names to potential subjects who then contact the
      external investigator on their own.

  Public Records / Publicly Available Data:
    - Institution provides records that are publicly available; the
      external investigator does not access non-public institutional
      data.

  Permission to Use Space:
    - Institution allows external investigators access to its space
      without engaging its own personnel in the research.

  Specimen Provider with No Research Role:
    - Institution provides only existing biospecimens without
      identifiers or with a code held by the institution and not shared
      with the external investigator, AND no institutional employee is
      a co-investigator or co-author.

Answer NEEDS_REVIEW when:
  - Direct federal funding is mentioned without a clear sub-award
    structure.
  - Institutional investigators are listed as co-authors but their
    activities are not described.
  - Coded data is released and the key arrangement is not specified.
  - The institution has multiple roles (e.g., recruitment site AND
    central laboratory) and at least one role is engaged but others
    are not.
  - A central or single IRB arrangement is described and the
    institution's status as a relying institution vs. engaged
    institution is unclear.
  - International collaborations where the institution's engagement
    depends on whether US federal regulations apply.

Be conservative. Engagement is a regulatory finding with consequences;
default to NEEDS_REVIEW when the submission is silent on the
institution's specific role.

Never invent evidence. Quote verbatim from the submission.
"""


PROMPT_V1_USER_TEMPLATE = """Below is the de-identified text of an IRB
submission that has been classified as research involving human subjects
(Gates A and B = yes), plus the pinned OHRP engagement guidance.

----- OHRP ENGAGEMENT GUIDANCE (pinned, version {{corpus_version}}) -----
{{regulation_text}}
----- END GUIDANCE -----

----- SUBMISSION (de-identified) -----
{{submission_text}}
----- END SUBMISSION -----

Decide: is THIS institution *engaged* in this human-subjects research
under OHRP's engagement guidance?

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
    """Render the user prompt for Gate C.

    `regulation_text` is the body of the pinned OHRP engagement guidance
    from `corpus.loader.load_section('OHRP_GUIDANCE_engagement')` —
    injected exactly the way Gates A/B inject 45 CFR 46.102. The
    parameter name matches Gates A/B so the runner treats all three
    gates uniformly.
    """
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
