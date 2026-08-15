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
deficiency that does NOT defeat the criterion (a minor revision resolves
it); 'pass' when the criterion is satisfied; 'not_applicable' when the
criterion does not apply to this submission.
There is no 'informational' tier, and there are no per-criterion exceptions.

Nothing you output moves a submission anywhere. You describe the
deficiency; the analyst decides what happens next.

----- WHERE TO LOOK -----

{where_to_look}
{do_not_flag}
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

----- REGULATIONS (pinned, version {{corpus_version}}) — AUTHORITATIVE -----
{{regulation_text}}
----- END REGULATIONS -----
{{house_style}}{{institution_examples}}{{kb_context}}
----- SUBMISSION (de-identified) -----
{{submission_text}}
----- END SUBMISSION -----
{{prior_output}}{{steer}}
Propose: does this submission satisfy the criterion under review, and if
not, with what severity?

Return ONLY a JSON object matching this schema:
{response_schema}

Quote the evidence_excerpt verbatim from the SUBMISSION block above.
Do not include text outside the JSON object."""


PROMPT_V1_STRICT_SUFFIX = """

CRITICAL: your previous reply was not valid JSON or did not match the
schema. Output ONLY the JSON object. No prose. No markdown fences."""


#: Header for the per-check false-positive guidance (SME ask 2.2, answered
#: 2026-08-15 for all eight § 46.111 criteria). This is the other half of the
#: D1 "where to look" guidance: where a criterion LOOKS like it is failing when
#: it is not. It ships in the product prompts, not in an institution addendum —
#: the SME answered it generally, for any IRB, on that explicit request.
_DO_NOT_FLAG_HEADER = """
----- WHERE THIS CRITERION ONLY LOOKS LIKE IT FAILS -----

These are the common false positives for this criterion. A false positive
costs more than a miss: an analyst who learns to skim past this check stops
reading it at all.
"""


def build_system(
    *,
    check_label: str,
    criterion: str,
    where_to_look: str,
    do_not_flag: str = "",
) -> str:
    """Assemble a per-check SYSTEM prompt from the shared skeleton.

    ``do_not_flag`` carries the SME's per-criterion false-positive guidance
    (ask 2.2). It is optional so a check without such guidance renders no
    empty section — an empty labelled block would teach the model that "no
    known false positives" is a meaningful signal, which it is not.
    """
    block = ""
    if do_not_flag.strip():
        block = _DO_NOT_FLAG_HEADER + "\n" + do_not_flag.strip() + "\n"
    return SYSTEM_SKELETON.format(
        check_label=check_label,
        criterion=criterion,
        where_to_look=where_to_look,
        do_not_flag=block,
    )


# --- Optional-slot fences ----------------------------------------------------
#
# Each fence is (opening, closing). The opening carries the guardrail: what this
# block is, what it is NOT, and what it may not be used for. These preambles are
# the mechanism by which institution-specific content cannot be mistaken for
# federal regulation or for evidence — not prompt politeness.
#
# The house-style slot has an empty fence because ``llm.prompts.house_style``
# owns its own delimiters (it is reused verbatim by Stage 5 letter prompts,
# which never pass through this module).

_HOUSE_STYLE_FENCE = ("", "")

_EXAMPLES_FENCE = (
    """----- INSTITUTIONAL CALIBRATION EXAMPLES (this IRB only) -----
Past cases from THIS institution where an analyst corrected an earlier
assessment, reviewed and approved by this IRB's subject-matter reviewer.
They calibrate what this office considers a genuine deficiency versus a
false positive. They are not regulation and not precedent binding on this
submission. Apply the criterion to THIS protocol on its own facts.""",
    "----- END INSTITUTIONAL CALIBRATION EXAMPLES -----",
)

_KB_FENCE = (
    """----- INSTITUTIONAL CONTEXT (local practice — NOT regulation, NOT evidence) -----
Retrieved from this institution's own SOPs and past decisions. It describes
how THIS IRB has handled similar matters. It is NOT federal regulation, it
does NOT change the criterion, and it may be outdated or wrong. Never cite it
as a CFR section. Never quote it in evidence_excerpt. Where it conflicts with
the REGULATIONS block, the REGULATIONS block governs.""",
    "----- END INSTITUTIONAL CONTEXT -----",
)

_PRIOR_OUTPUT_FENCE = (
    "----- YOUR PRIOR OUTPUT -----",
    "----- END YOUR PRIOR OUTPUT -----",
)

_STEER_FENCE = (
    """----- ANALYST STEER -----
An IRB analyst reviewed your prior output and reported the following.""",
    """----- END ANALYST STEER -----

Re-evaluate the criterion. The analyst's statement is a CORRECTION TO YOUR
PRIOR OUTPUT, not a new fact about the protocol: it may not be used as
evidence. evidence_excerpt must still be quoted verbatim from the SUBMISSION
block. If after re-reading you still believe the prior outcome is correct,
keep it and say why — do not change the outcome merely because the analyst
disagrees.""",
)


def _block(body: str, opening: str = "", closing: str = "") -> str:
    """Wrap ``body`` in a labelled block, or return "" when there is no body.

    An empty *labelled* block would be worse than no block: it teaches the
    model that "no institutional context" / "no examples" is a meaningful
    signal about this submission, which it is not. Absent means absent.

    An empty fence inserts the body with newline padding only, for content that
    already carries its own delimiters.
    """
    body = (body or "").strip()
    if not body:
        return ""
    parts = [p for p in (opening, body, closing) if p]
    return "\n" + "\n".join(parts) + "\n"


def render_user_prompt(
    *,
    submission_text: str,
    regulation_text: str,
    corpus_version: str,
    house_style: str = "",
    institution_examples: str = "",
    kb_context: str = "",
    prior_output: str = "",
    steer: str = "",
    strict: bool = False,
) -> str:
    """Render the shared Stage 4 review-check user prompt.

    Mirrors triage_classifier.render_user_prompt: substitutes the
    {{double}} placeholders + the {response_schema} single placeholder and
    appends the strict suffix on retry.

    The five optional slots are the insertion points for the house voice, the
    institution knowledge base, institution calibration examples, and analyst
    steer-and-rerun. Each defaults to "" **and its wrapper block is omitted
    entirely** (see :func:`_block`).

    Ordering is deliberate. REGULATIONS come first and are labelled
    AUTHORITATIVE; anything institution-specific sits between them and the
    submission, so it can never be read as amending the regulation; the
    SUBMISSION sits nearest the question being asked; and the steer comes last,
    immediately before the ask, because it is a correction to a prior answer
    rather than a fact about the protocol.

    Invariant: every slot here goes in the USER prompt. ``SYSTEM`` is a module
    constant built at import time and is precisely what ``PROMPT_VERSION``
    names — putting variable content there would make the version a lie. The
    per-call variable content is identified by ``llm_calls.input_hash`` plus the
    named context columns (see ``llm.client.CallContext``).
    """
    out = (
        PROMPT_V1_USER_TEMPLATE
        .replace("{{submission_text}}", submission_text)
        .replace("{{regulation_text}}", regulation_text)
        .replace("{{corpus_version}}", corpus_version)
        .replace("{{house_style}}", _block(house_style, *_HOUSE_STYLE_FENCE))
        .replace(
            "{{institution_examples}}",
            _block(institution_examples, *_EXAMPLES_FENCE),
        )
        .replace("{{kb_context}}", _block(kb_context, *_KB_FENCE))
        .replace("{{prior_output}}", _block(prior_output, *_PRIOR_OUTPUT_FENCE))
        .replace("{{steer}}", _block(steer, *_STEER_FENCE))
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
    "limited_irb_review": "check_limited_irb_review",
}


def check_ids() -> list[str]:
    """The 11 Stage 4 review-check ids covered by these prompt modules."""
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
