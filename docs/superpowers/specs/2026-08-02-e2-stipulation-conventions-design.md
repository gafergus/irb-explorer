# E2 — Stipulation language conventions + drafting aid (design spec)

**Date:** 2026-08-02 · **Status:** for review · **Scope:** replace the E2
placeholder with real conventions, and seed stipulation drafts from
confirmed Stage-4 findings so the analyst edits rather than types.

Closes the `# OPEN: E2` marker in `src/letters/stipulation_conventions.py`
and the `# OPEN: E2` note on the `stipulations` table in the R6 spec.
Builds on merged R6 (`determinations` / `stipulations` /
`determination_letters`, migration 0015–0016). **No migration.**

## 0. SME input this encodes

Delivered 2026-08-02 (verbatim framing):

> Stipulations should be written using clear and imperative language.
> They should tell investigators exactly what to do, i.e. what to revise
> or which additional documents/information to include.

With three worked examples of the imperative form, and:

> When it is unclear whether a protocol meets the .111 (IRB approval)
> criteria, it is also acceptable to write more 'open-ended'
> stipulations

with three worked examples of that form.

Resolutions on the two sub-questions the guidance did not cover. Both are
**engineering defaults pending SME confirmation** — asked as Q2 and Q3 of
the 2026-08-02 SME note:

- **Specificity (E2.2 Q3):** name the document and section; add a page
  reference **when one can be resolved deterministically**, never
  otherwise. Mechanism in §4. If the SME comes back preferring
  section-only, the change is dropping the `page` field from the
  rendered text — §4 stays as-is, since it is what makes either answer
  safe.
- **Deadlines (E2.2 Q4):** letter-level only. One `response_due_date`
  for the whole set, as `contingent.md` already renders. **No
  per-stipulation deadline, no schema change.** The 30-day default
  itself is unresolved — see §8.

## 1. The two forms

`StipulationForm` (new `StrEnum` in `letters/stipulation_conventions.py`):

- **`DIRECTIVE`** — used when the deficiency is known. Imperative,
  opens "Please <verb>", names the target document **and** section,
  states exactly **one** action.
  *"Please revise the 'Risks' section of the protocol to include the
  risks of the investigational device."*
- **`CLARIFICATION`** — used when it is genuinely unclear whether the
  §46.111 criteria are met. Either a direct question or "It is unclear
  whether X. Please clarify…".
  *"It is unclear whether the MRI utilized in this study will be
  operated in accordance with its labeling. Please clarify whether the
  machine will operate in 'research mode' or another mode outside of its
  approved labeling."*

The distinction is **substantive, not stylistic**: the open-ended form
signals real uncertainty about criteria compliance, not a softer way of
asking for a revision. This matters because it decides the form
selection rule in §2.

## 2. Form derives from the analyst's own Stage-4 disposition

Never model-chosen. `FindingStatus` already carries the signal:

| Finding status | Form |
|---|---|
| `needs_pi_clarification` | `CLARIFICATION` |
| `accepted` / `modified` | `DIRECTIVE` |
| `rejected` | no stipulation (finding not kept) |

This reuses a decision the analyst already made at Stage 4, so the
imperative/open-ended choice is never guessed. The panel exposes a
per-row toggle to flip the form and re-draft that single line.

## 3. `src/letters/stipulation_conventions.py` — rewritten

Replaces the placeholder wholesale. `E2_DEFINED = True`,
`E2_SOURCE = "SME guidance 2026-08-02"`.

- `StipulationForm` — the enum above.
- `Stipulation` — gains `form: StipulationForm` alongside the existing
  `seq` / `text` / `citation`.
- `format_stipulation(stip) -> str` — `N. <text> (<citation>)`.
  Unchanged shape: **E1.5 Q8** (numbering, per-criterion sub-headers,
  citation placement) is still SME-open, so the current inline
  parenthetical stands and the `# OPEN: E1.5 Q8` marker stays.
- `render_stipulations(stips) -> str` — the `{{ stipulations }}` slot.
- `validate_stipulation(text, form) -> list[ConventionViolation]` —
  **advisory lint, never blocking.** Flags: missing imperative opener
  (`DIRECTIVE`), no named document or section, multiple actions bundled
  into one stipulation, hedges ("consider", "may want to"), and a
  `CLARIFICATION` that never actually asks. Heuristic by nature, so it
  warns and never rejects analyst text.

## 4. Anchor resolution — `src/determination/anchors.py` (new)

How "page when available" stays honest.

**The problem:** parsers persist `sections[].heading` and
`sections[].page` into `parsed_path`, but `deidentify_document_task`
flattens to `redacted_text`. By the time a Stage-4 finding exists, its
`evidence_excerpt` has **no page attached**. Page refs are recoverable,
not present.

`resolve_anchor(session, finding) -> DocumentAnchor | None`:

1. Load `evidence_doc_id`'s `ParsedDocument` from `parsed_path`.
2. Find the section whose text contains the excerpt.
3. Return `{filename, kind, section_heading, page}`.

**Redaction mismatch:** the excerpt came from de-identified text, so
exact matching fails wherever redaction replaced a name. Match on the
longest redaction-free run of the excerpt; fall back to normalized token
overlap above a threshold.

**No confident match → `None`**, and the draft then names only the
document and section. **A page number is never generated by a model and
never guessed.** This is the guardrail that makes the "when available"
answer safe rather than a hallucination vector.

## 5. `stipulation_drafter` prompt v1

New versioned module `src/llm/prompts/stipulation_drafter.py`.
`PROMPT_ID = "stipulation_drafter"`, `PROMPT_VERSION = "v1"`.

- SYSTEM encodes the two forms and carries the **six SME examples as
  few-shot**, split by form.
- Input per call: `check_id`, `severity`, the finding text
  (`modified_text` if the analyst edited it, else `finding_text`),
  `evidence_excerpt`, the resolved anchor (or its absence), and the
  corpus-injected section text for `citation_section_id`.
- Output schema: `StipulationDraft { text: str }` — **the sentence
  only**.

Form and citation are **not** in the output schema. Form comes from
§2, citation comes from the finding. Hard constraint #1 holds
structurally: no model-invented citations, because the model is never
asked for one.

Per convention the prompt injects regulation text via `corpus.loader`
and never embeds it.

## 6. `src/determination/stipulation_drafter.py` — the runner

`draft_stipulations(session, submission_id) -> list[StipulationDraft]`

- Selects kept findings (`_KEPT_STATUSES` from
  `determination/workflow.py`), ordered by check route.
- One LLM call per finding, through the gateway with
  `provider=`/`model=` from the new settings (§7).
- **`required_docs` findings take a deterministic path — no LLM call.**
  A missing required document renders from the
  `corpus/document_requirements.yaml` label: *"Please include a copy of
  the {label} for this study."* That is SME example 3's exact shape and
  needs no generation.
- **Per-finding failure isolation**, mirroring the R5 review runner: a
  failed draft yields no stipulation, records
  `determination.stipulation_draft_failed`, and continues. A failure
  costs the analyst one hand-typed line, never the whole set.
- Strict-retry on parse failure, then give up on that finding.

**Drafts are not persisted.** The endpoint returns them; the analyst
edits and POSTs through the existing replace-whole-set API. Nothing
reaches the `stipulations` table that an analyst did not submit —
constraint #3 stays honest and the R6 API is untouched.

## 7. Surface area

- **API** — `POST /api/submissions/{id}/determination/stipulations/draft`
  → `{drafts: [{seq, form, text, citation_section_id, anchor}]}`.
  Persists nothing. Same auth as the other determination routes.
  Refuses unless the determination outcome is `contingent`.
- **Frontend** — `DeterminationPanel`: a "Draft from findings" button on
  contingent; fills the editable stipulation list; per-row form toggle;
  advisory convention chips from `validate_stipulation`.
- **Settings** — `stipulation_provider` / `stipulation_model` on
  `LLMSettings`, mirroring `review_provider` / `review_model`.
- **Audit** — `determination.stipulations_drafted` (count only),
  `determination.stipulation_draft_failed` (check_id only). Both
  content-free.

## 8. What this does NOT decide

- **E1.5 Q8/Q9** — stipulation listing format and whether the contingent
  letter restates the driving .111 criteria. Still SME-open; the current
  format stands and the marker stays.
- **E3** — PI revision intake shape. Unrelated to wording.
- **The 30-day default** — `build_tokens` hardcodes
  `today + timedelta(days=30)`. If the SME says the window is
  institutional policy, that becomes a settings value. Flagged in the
  SME note (Q3); **not changed here.**
- **Whether "Please" is mandatory** — all six SME examples use it, so
  the validator warns on its absence, but it does not reject.

## 9. Testing

- Conventions: rendering per form; validator fires on each violation
  class; validator never blocks.
- Anchors: exact match; redaction-mismatch match; no-match → `None`;
  a `None` anchor never yields a page in the drafted text.
- Form mapping: each `FindingStatus` → expected form; `rejected` yields
  no stipulation.
- Runner: `required_docs` takes the deterministic path with **zero** LLM
  calls; per-finding failure isolation leaves other drafts intact;
  drafts are not persisted.
- API: refuses non-contingent outcomes; returns without writing rows.
