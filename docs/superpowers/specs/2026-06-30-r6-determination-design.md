# R6 — Stage 5 Determination (design spec)

**Date:** 2026-06-30 · **Status:** for review · **Scope:** Phase 1 of R6
(determination + stipulations + letters). The Contingent **PI
revision-adequacy loop is explicitly phased out** to a fast-follow.

Builds on the merged Stages 1–4 on `main`. Mirrors the jurisdictional
(R3) and review (R5) patterns: a runner/suggestion layer, an analyst
HITL decision chokepoint, a state view-model API, and a panel. Every
letter is a **draft until the analyst confirms** (hard constraint #6).

## 1. Outcome model

`DeterminationOutcome` (new `StrEnum` in `db/models.py`):
`approved · contingent · deferred · disapproved · not_research · nhsr ·
not_engaged`.

- The last three are set by the **Stage 2 short-circuit** and are not
  chosen here — R6 records them if already present but the panel only
  offers the four review-path outcomes.
- Analyst-selectable in R6: **approved / contingent / deferred /
  disapproved**.

### Suggested outcome (deterministic — no LLM)

Computed from the **confirmed** Stage 4 findings (accepted/modified,
not rejected) + the required-docs check:

- any confirmed **major** finding, or a **missing required** document →
  suggest **contingent**
- otherwise → suggest **approved**
- **deferred / disapproved** are never auto-suggested (analyst judgment)

The suggestion pre-fills the outcome; the analyst confirms or changes it
(`suggest → confirm`). Recorded as `determination.outcome_suggested`.

## 2. Data model (migration 0015)

- **`determinations`** — one row per submission (unique
  `submission_id`). Columns: `id`, `submission_id` (FK),
  `suggested_outcome`, `outcome` (nullable until decided), `rationale`
  (Text — the letter's smoothed-prose slot, analyst-editable),
  `decided_by` (users FK, nullable), `decided_at` (nullable),
  `created_at`.
- **`stipulations`** — Contingent only. `id`, `determination_id` (FK),
  `seq` (int, numbered), `text` (Text — analyst-authored), `citation_
  section_id` (String(64), validated against the corpus loader),
  `created_at`. `# OPEN: E2` — stipulation *wording conventions* are
  SME-owned and not yet delivered; text is free-form until E2 lands.
- **`determination_letters`** — `id`, `determination_id` (FK),
  `template_id`, `rendered_markdown` (Text), `token_values` (JSON),
  `confirmed_at` (nullable — **null = draft**), `blob_ref` (path under
  `STORAGE_DIR/letters/{sha}.md`), `created_at`.

## 3. Letter generator (`src/letters/generator.py`)

`generate_letter(session, determination) -> DeterminationLetter`:

- Outcome → template map: `approved`→`approved.md`,
  `contingent`→`contingent.md`, `deferred|disapproved`→
  `deferred_disapproved.md`. (Jurisdictional outcomes map to their
  existing templates but are issued at Stage 2.)
- Fills slots from the study/submission: `determination_date`,
  `submission_id`, `pi_name`, `study_title`, `pathway`,
  `approved_documents`, etc.
- `{{ stipulations }}` — numbered list, each line `N. <text> (<citation
  resolved via corpus.loader>)`.
- `{{ rationale }}` — analyst-authored; **optional** small LLM
  prose-smoothing pass through `src/llm/client.py` (audit-logged, never
  touches citations). Off by default in Phase 1; analyst types the
  rationale.
- Writes a `determination_letters` row with `confirmed_at = null`.
- **Citations resolve deterministically**; a stipulation citing an
  unknown section is rejected (hard constraint #1).

`confirm_letter(...)`: re-validates every citation, sets `confirmed_at`,
writes the blob, records `determination.letter_confirmed`. No code path
issues an unconfirmed letter (hard constraint #6).

## 4. API (`src/api/determination.py`)

Mirrors `api/jurisdictional.py`. All routes session-gated.

- `POST /submissions/{id}/determination/run` — preflight: **review
  stage complete**; computes the suggested outcome, upserts the
  `determinations` draft, returns state. (Deterministic; 200.)
- `GET  /submissions/{id}/determination` — `DeterminationState`
  view-model: suggested + chosen outcome, findings summary,
  stipulations, letter draft/confirmed status.
- `POST /submissions/{id}/determination/decision` — analyst sets
  `outcome` + `rationale`; records `determination.outcome_chosen`;
  drives stage transitions (§6).
- `POST /submissions/{id}/determination/stipulations` — add/edit/remove
  (Contingent). Each validated for citation resolution.
- `POST /submissions/{id}/determination/letter` — generate the draft
  letter (`determination.letter_drafted`).
- `POST /submissions/{id}/determination/letter/confirm` — confirm/issue
  (`determination.letter_confirmed`).

## 5. Frontend (`DeterminationPanel.tsx`)

Appears when the determination stage is `applicable`. Mirrors
`ReviewPanel`. Shows the suggested outcome + a confirmed-findings
summary; an **outcome dropdown** typed to the four review-path values
(TS compiler enforces vocabulary); for **Contingent**, a
`StipulationEditor` (numbered rows: text + citation picker); a
**rationale** textarea; **Generate draft letter** → `LetterPreview`
(rendered markdown); an explicit **Confirm & issue** action. No
auto-confirm. Wired via a `useDetermination` hook that invalidates
`["studies", id]` so the stepper updates.

## 6. Stage transitions

- Determination stage flips `pending → applicable` when the **review
  stage completes** (added to the review-completion path, mirroring how
  triage activation works in R4).
- On confirmed outcome:
  - **approved** → determination stage `completed`; **post_approval**
    stage activated (`stage.applicability_activated`).
  - **deferred / disapproved** → determination stage `completed`;
    terminal (no post_approval).
  - **contingent** → letter issued as a draft-then-confirmed contingent
    letter; determination stage **stays applicable** pending the
    (phased) revision-adequacy loop. Post_approval not yet activated.

## 7. Tests

- `tests/db/` — determination / stipulation / determination_letter models.
- `tests/determination/test_workflow.py` — suggested-outcome logic across
  finding combinations; stage-transition rules.
- `tests/letters/test_generator.py` — template selection, token fill,
  stipulation rendering, citation resolution, **draft has
  `confirmed_at is None`**, confirm refuses an unresolved citation.
- `tests/api/test_determination.py` — run/decision/stipulations/letter/
  confirm; preflight (review must be complete); draft-then-confirm
  enforcement; audit rows emitted.
- Vocabulary: outcome column only accepts enum values.

## 8. Out of scope (phased fast-follow)

- Contingent **PI revision intake + per-stipulation adequacy loop**
  (`revisions` table, adequate/inadequate marking, re-issue → Approved).
- LLM rationale smoothing on by default (E1.4 SME question open).
- E2 stipulation **wording conventions** (SME-owned; `# OPEN`).

## 9. Hard-constraint checklist

1. Citations resolve — enforced in generator + confirm. ✔
2. No finding without evidence — inherited from Stage 4. ✔
3. No automated determination — outcome is analyst-confirmed HITL. ✔
4. All LLM calls audit-logged — optional rationale pass via client. ✔
5. Vocabulary discipline — outcome enum + TS types. ✔
6. Letters are drafts until confirmed — `confirmed_at` null until the
   explicit confirm action. ✔
8. Stage applicability tracked — determination + post_approval flips
   are audit-logged. ✔
