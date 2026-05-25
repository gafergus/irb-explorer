"""Stage 2 Gate C — Is the institution engaged in the research?

DRAFT — pending SME (Michale Rossano, Melissa Scotti) review.
Bump PROMPT_VERSION on any text change.

# OPEN: validated against Claude only — non-Anthropic providers (OpenAI/Azure)
# will need SME validation before this prompt is trusted under those
# deployments. See multi-provider plan, Phase 2.

Anchored on OHRP "Guidance on Engagement of Institutions in Human
Subjects Research." This guidance is not currently in the pinned corpus
under `corpus/ohrp_guidance/` — see SME_REVIEW.md §1.5; SMEs select the
canonical version. Until that lands, the prompt embeds the OHRP
operative criteria as a fallback. Once the guidance enters the corpus,
the runtime injects it the same way Gates A/B inject 46.102.
"""

from __future__ import annotations

PROMPT_ID = "jurisdictional_institution_engaged"
PROMPT_VERSION = "v1-draft"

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
(Gates A and B = yes).

{{ohrp_guidance_section}}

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


_OHRP_FALLBACK = """----- OHRP ENGAGEMENT CRITERIA (operative summary) -----
An institution is engaged in human subjects research when its employees
or agents, for the purposes of the research, do any of the following:
  (a) intervene or interact with living individuals;
  (b) obtain individually identifiable private information about
      living individuals;
  (c) obtain the informed consent of human subjects; or
  (d) receive a direct federal HHS award to support the research, even
      if subrecipients carry out the activities.

Source: OHRP "Guidance on Engagement of Institutions in Human Subjects
Research." (Until the SME selects which version of this guidance enters
the pinned corpus, this operative summary is used in place of full
guidance text.)
----- END OHRP ENGAGEMENT CRITERIA -----"""


def render_user_prompt(
    *,
    submission_text: str,
    ohrp_guidance_text: str | None = None,
    strict: bool = False,
) -> str:
    """Render the user prompt for Gate C.

    `ohrp_guidance_text` is the pinned guidance from
    `corpus.loader.load_section(...)`. If None (guidance not yet in the
    corpus), the prompt falls back to the operative summary embedded
    above. Bumping the OHRP guidance version that lands in the corpus
    requires bumping PROMPT_VERSION here (the audit trail must capture
    which guidance text was in scope).
    """
    guidance_block = ohrp_guidance_text or _OHRP_FALLBACK
    out = (
        PROMPT_V1_USER_TEMPLATE
        .replace("{{submission_text}}", submission_text)
        .replace("{{ohrp_guidance_section}}", guidance_block)
        .replace("{response_schema}", RESPONSE_SCHEMA_DESCRIPTION)
    )
    if strict:
        out += PROMPT_V1_STRICT_SUFFIX
    return out
