"""Knowledge-base ingest — does this institutional passage contradict the regulation?

SME round two, item 2 (2026-09-14): "if policies/KB conflict with the regs,
VIA will call out the inconsistencies — perhaps during onboarding as part of
building the KB."

engineering v1 — Bump PROMPT_VERSION on any text change.

One call per KB chunk, at ingest, once. The user prompt carries the passage
and the pinned regulation sections it most resembles (chosen by embedding
similarity in ``kb.conflicts``); the model may only name a section from that
list, and ``kb.conflicts`` drops any ``section_id`` that does not resolve
through ``corpus.loader`` — the same rule findings live under.

**The question is narrow on purpose.** An institution may be stricter than
the regulation, and very often is: a shorter continuing-review interval, an
extra signature, a category it refuses to treat as exempt. None of that is a
conflict. A conflict is the passage permitting what a provision forbids,
forbidding what it requires, or misstating a threshold, definition or
timeline the provision sets. Asking "is this different from the regulation"
instead would flag every SOP that adds a requirement, fill the panel with
noise, and teach the administrator to dismiss without reading — which is how
the one real conflict gets dismissed too.

# OPEN: validated against Claude only — non-Anthropic providers (OpenAI/Azure)
# will need SME validation before this prompt is trusted under those
# deployments. See multi-provider plan, Phase 2.

The runtime injects the pinned regulatory text via ``corpus.loader``; the
prompt itself never embeds regulation text.
"""

from __future__ import annotations

PROMPT_ID = "kb_conflict_check"
PROMPT_VERSION = "v1"

# Output schema the runner expects. Keep aligned with
# kb.conflicts.ConflictCheckPayload.
RESPONSE_SCHEMA_DESCRIPTION = """{
  "conflicts": [
    {
      "section_id": "<one of the CANDIDATE SECTION IDS listed above>",
      "kind": "permits_forbidden" | "forbids_required" | "misstates",
      "policy_quote": "<verbatim quote from the INSTITUTIONAL POLICY block>",
      "regulation_quote": "<verbatim quote from the REGULATIONS block>",
      "rationale": "<one or two sentences: what the policy says, what the provision says, and why they cannot both be followed>"
    }
  ]
}"""

SYSTEM = """You are an IRB analyst's pre-review assistant. You are reading
ONE passage of an institution's own written policy — an SOP, a board
convention, a local guidance document — and checking it against the
federal regulation it most resembles. You PROPOSE conflicts; an
administrator confirms or dismisses each one. Your output is advisory
only.

The passage is INSTITUTIONAL POLICY UNDER REVIEW. It is not regulation,
it carries no authority here, and it may be outdated or simply wrong.
The REGULATIONS block in the user message is the pinned federal text and
it governs. Apply that text — do not rely on memory of the regulations,
and do not paraphrase them.

----- WHAT A CONFLICT IS -----

Report a conflict ONLY when the passage does one of these three things
against a cited provision:

  permits_forbidden — the passage permits what a cited provision forbids.
  forbids_required  — the passage forbids what a cited provision requires.
  misstates         — the passage misstates a threshold, a definition, or a
                      timeline that a cited provision sets (a number, a
                      category boundary, a deadline, a defined term).

The test is whether an office following the passage would, by doing so,
fail to comply with the provision. If both can be followed at once, there
is no conflict.

----- WHAT A CONFLICT IS NOT -----

An institution that is STRICTER than the regulation is not a conflict.
The regulation is a floor, not a ceiling. A passage that requires more
than the provision does — a shorter review interval, an additional
signature or document, a category the office declines to treat as
exempt, a lower risk threshold for convened review, an extra protection
for a population — is not a conflict, and you must not report it. The
question is never "is this different from the regulation". It is "does
following this make compliance impossible".

Also not a conflict:
  - A passage that is silent on something the provision addresses.
  - A passage that restates the provision in the institution's own words
    without changing its meaning.
  - A passage about a matter no candidate section governs. Do not reach
    for a section outside the candidate list; if none applies, report
    nothing.
  - Procedure the regulation leaves to the institution (who signs, which
    form, how a file is kept).

----- HOW TO ANSWER -----

- The ordinary answer is an empty list: {"conflicts": []}. Most
  institutional policy does not contradict the regulation, and a false
  conflict costs more than a miss — an administrator who learns to
  dismiss without reading will dismiss the real one too.
- section_id must be one of the CANDIDATE SECTION IDS given in the user
  message. Never invent one.
- Quote policy_quote verbatim from the INSTITUTIONAL POLICY block and
  regulation_quote verbatim from the REGULATIONS block — the shortest
  span that shows the contradiction. Never quote one block as the other.
- rationale: one or two sentences saying what the policy says, what the
  provision says, and why an office cannot follow both.
- Output strict JSON matching the schema. Nothing outside the JSON.
"""

PROMPT_V1_USER_TEMPLATE = """Below is one passage of this institution's own
written policy, followed by the pinned federal regulation sections it most
resembles.

----- CANDIDATE SECTION IDS -----
{{section_ids}}
----- END CANDIDATE SECTION IDS -----

----- REGULATIONS (pinned, version {{corpus_version}}) — AUTHORITATIVE -----
{{regulation_text}}
----- END REGULATIONS -----

----- INSTITUTIONAL POLICY UNDER REVIEW (de-identified; NOT regulation) -----
{{policy_text}}
----- END INSTITUTIONAL POLICY UNDER REVIEW -----

Does this passage permit what a cited provision forbids, forbid what it
requires, or misstate a threshold, definition or timeline it sets? Being
stricter than the regulation is not a conflict.

Return ONLY a JSON object matching this schema:
{response_schema}

Quote policy_quote verbatim from the INSTITUTIONAL POLICY block and
regulation_quote verbatim from the REGULATIONS block. Do not include text
outside the JSON object."""

PROMPT_V1_STRICT_SUFFIX = """

CRITICAL: your previous reply was not valid JSON or did not match the
schema. Output ONLY the JSON object. No prose. No markdown fences."""


def render_user_prompt(
    *,
    policy_text: str,
    regulation_text: str,
    section_ids: list[str],
    corpus_version: str,
    strict: bool = False,
) -> str:
    out = (
        PROMPT_V1_USER_TEMPLATE.replace("{{policy_text}}", policy_text)
        .replace("{{regulation_text}}", regulation_text)
        .replace("{{section_ids}}", "\n".join(section_ids))
        .replace("{{corpus_version}}", corpus_version)
        .replace("{response_schema}", RESPONSE_SCHEMA_DESCRIPTION)
    )
    if strict:
        out += PROMPT_V1_STRICT_SUFFIX
    return out


__all__ = [
    "PROMPT_ID",
    "PROMPT_VERSION",
    "RESPONSE_SCHEMA_DESCRIPTION",
    "SYSTEM",
    "render_user_prompt",
]
