"""Stage 4 review checks — shared prompt skeleton.

The 10 per-check prompt modules (`check_<check_id>.py`) stay tiny by
reusing the common reviewer role, the SME-confirmed A5 two-tier severity
rubric, the response schema, and the user-prompt renderer defined here.

Each per-check module supplies only its own `CHECK_LABEL`, `CRITERION`,
and `WHERE_TO_LOOK`, then calls `build_system(...)` to assemble its
`SYSTEM`. The user prompt is shared verbatim across all checks via
`render_user_prompt` (re-exported by each module).

Bump the per-module `PROMPT_VERSION` on any text change — including
changes to this shared skeleton that alter a module's rendered SYSTEM.

# OPEN: validated against Claude only — non-Anthropic providers
# (OpenAI/Azure) will need SME validation before these prompts are
# trusted under those deployments. See multi-provider plan, Phase 2.

The runtime injects the pinned regulatory text (the §46.111 / §46.116 /
§46.117 / §46.104 / §46.110 sections per the check's CITATION_IDS) into
the user prompt via `corpus.loader`; the prompts themselves never embed
regulation text.
"""

from __future__ import annotations

# Output schema every Stage 4 review check returns. Keep aligned with the
# ReviewCheck columns + ReviewOutcome enum in src/db/models.py.
RESPONSE_SCHEMA_DESCRIPTION = """{
  "outcome": "pass" | "fail_major" | "fail_minor" | "not_applicable",
  "finding_text": "<empty when outcome is pass or not_applicable; else a one-paragraph deficiency description>",
  "evidence_excerpt": "<verbatim quote from the SUBMISSION text supporting the outcome>",
  "reasoning": "<one or two sentences citing the regulatory criterion>",
  "confidence": "low" | "medium" | "high"
}"""


# Common reviewer role + the A5 severity rubric + the propose-not-decide
# discipline. `{check_label}`, `{criterion}`, and `{where_to_look}` are
# filled by build_system().
SYSTEM_SKELETON = """You are an IRB analyst's pre-review assistant. You
evaluate one specific § 45 CFR 46 approval criterion for a submission:

  {check_label}

The criterion (the standard the protocol must meet):
  {criterion}

You PROPOSE an outcome for this single criterion — you never decide. The
analyst dispositions every finding; your output is advisory only.

The pinned regulatory text for this criterion is provided in the user
message. Apply that text — do not rely on memory of the regulations, and
do not paraphrase them.

Output strict JSON matching the schema. Quote evidence verbatim from the
SUBMISSION block (not the regulation block).

----- SEVERITY RUBRIC -----

Severity follows the SME-confirmed two-tier rubric: outcome 'fail_major'
when the protocol FAILS the criterion itself (the approval criterion at
this CFR section is not satisfied); outcome 'fail_minor' when there is a
deficiency that does NOT defeat the criterion (it can move forward to the
convened meeting with a minor revision); 'pass' when the criterion is
satisfied; 'not_applicable' when the criterion does not apply to this
submission. There is no 'informational' tier.

----- WHERE TO LOOK -----

{where_to_look}

----- HOW TO ANSWER -----

- Propose, never decide. The analyst dispositions every finding.
- finding_text is "" when the outcome is 'pass' or 'not_applicable';
  otherwise it is a one-paragraph description of the deficiency.
- Quote the evidence_excerpt verbatim from the SUBMISSION block — the
  passage that most directly supports the proposed outcome. Never quote
  the regulation block as evidence. Never invent evidence; if the
  submission is silent on a fact you need, say so in reasoning and lower
  confidence.
- reasoning: one or two sentences citing the regulatory criterion that
  drove the outcome.
- confidence: prefer a lower confidence when uncertain and explain why in
  reasoning. The analyst would rather review a low-confidence proposal
  than trust an overconfident one.
"""


PROMPT_V1_USER_TEMPLATE = """Below is the de-identified text of an IRB
submission, plus the pinned regulatory text for the criterion under
review.

----- REGULATIONS (pinned, version {{corpus_version}}) -----
{{regulation_text}}
----- END REGULATIONS -----

----- SUBMISSION (de-identified) -----
{{submission_text}}
----- END SUBMISSION -----

Propose: does this submission satisfy the criterion under review, and if
not, with what severity?

Return ONLY a JSON object matching this schema:
{response_schema}

Quote the evidence_excerpt verbatim from the SUBMISSION block above.
Do not include text outside the JSON object."""


PROMPT_V1_STRICT_SUFFIX = """

CRITICAL: your previous reply was not valid JSON or did not match the
schema. Output ONLY the JSON object. No prose. No markdown fences."""


def build_system(*, check_label: str, criterion: str, where_to_look: str) -> str:
    """Assemble a per-check SYSTEM prompt from the shared skeleton."""
    return SYSTEM_SKELETON.format(
        check_label=check_label,
        criterion=criterion,
        where_to_look=where_to_look,
    )


def render_user_prompt(
    *,
    submission_text: str,
    regulation_text: str,
    corpus_version: str,
    strict: bool = False,
) -> str:
    """Render the shared Stage 4 review-check user prompt.

    Mirrors triage_classifier.render_user_prompt: substitutes the
    {{double}} placeholders + the {response_schema} single placeholder and
    appends the strict suffix on retry.
    """
    out = (
        PROMPT_V1_USER_TEMPLATE
        .replace("{{submission_text}}", submission_text)
        .replace("{{regulation_text}}", regulation_text)
        .replace("{{corpus_version}}", corpus_version)
        .replace("{response_schema}", RESPONSE_SCHEMA_DESCRIPTION)
    )
    if strict:
        out += PROMPT_V1_STRICT_SUFFIX
    return out


# check_id → module name (under this package). get_prompt() imports lazily
# to avoid a circular import (each per-check module imports check_shared).
_CHECK_MODULE_NAMES: dict[str, str] = {
    "risks_minimized": "check_risks_minimized",
    "risks_reasonable_to_benefits": "check_risks_reasonable_to_benefits",
    "equitable_selection": "check_equitable_selection",
    "informed_consent": "check_informed_consent",
    "documentation_of_consent": "check_documentation_of_consent",
    "data_monitoring": "check_data_monitoring",
    "privacy_confidentiality": "check_privacy_confidentiality",
    "vulnerable_populations_protections": "check_vulnerable_populations_protections",
    "exempt_eligibility": "check_exempt_eligibility",
    "expedited_eligibility": "check_expedited_eligibility",
}


def check_ids() -> list[str]:
    """The 10 Stage 4 review-check ids covered by these prompt modules."""
    return list(_CHECK_MODULE_NAMES)


def get_prompt(check_id: str):
    """Return the prompt module for a check id (lazy import)."""
    import importlib

    try:
        module_name = _CHECK_MODULE_NAMES[check_id]
    except KeyError as exc:
        raise KeyError(f"no Stage 4 review-check prompt for {check_id!r}") from exc
    return importlib.import_module(f"{__package__}.{module_name}")


def _build_registry() -> dict[str, object]:
    return {check_id: get_prompt(check_id) for check_id in _CHECK_MODULE_NAMES}


# check_id → prompt module. The runner (Task 3) uses this. Resolved eagerly
# at import time so callers can index it directly; per-check modules import
# this module first, so the imports here are already past the circular edge.
CHECK_PROMPTS: dict[str, object] = _build_registry()
