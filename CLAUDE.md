# CLAUDE.md

Orientation for Claude Code working in this repo. The full design lives in
[design.md](design.md); the SME validation packet lives in
[SME_REVIEW.md](SME_REVIEW.md); the forward-looking phase plan is
[SME_ROADMAP.md](SME_ROADMAP.md). This file is the operational quick-ref.

## Status snapshot (Phase R1 in progress)

The v0.1 foundation is complete and shipped: parse + de-identify + 49-section
45 CFR 46 corpus + check-mapping validator + LLM gateway + audit log + 26
passing tests. Phase **R1** of the v0.2 rebuild is in flight — realigning
the system around the 6-stage IRB workflow shown in `IMG_6081.png`. See
[SME_ROADMAP.md](SME_ROADMAP.md) for R2–R8.

Phase R3+ field extraction is blocked on the partner's actual IRB
application form (design.md §10 Q1, Q2). Do not start R3 work without those
artifacts.

## The 6-Stage Architecture

Every PR should reinforce this shape; never re-introduce a linear pipeline:

```
Stage 1 Intake → Stage 2 Jurisdictional → Stage 3 Triage → Stage 4 Review
              → Stage 5 Determination → Stage 6 Post-Approval
```

Stages are **applicability-tagged**, not strictly sequential. A "Not
Research" call at Stage 2 short-circuits Stages 3, 4, 6. Each submission
carries a `submission_stages` record per stage with state in
`{pending, applicable, not_applicable, skipped}`. See design.md §5.13.

## Conventions

- **Python 3.12.** Type hints everywhere. Functions under 100 lines.
- **Layout: flat `src/`.** No nested `src/irb_explorer/`. Modules import as
  their directory names. Distribution name `irb_explorer` is declared in
  `pyproject.toml` only.
- **Pydantic v2** for every LLM input/output schema, settings, parsed
  documents, and API request/response models.
- **LLM gateway.** Every LLM call goes through
  [`src/llm/client.py`](src/llm/client.py). No exceptions — the audit log
  depends on it. The client writes one `llm_calls` row + one
  `audit_events` row + full input/output blobs to
  `{STORAGE_DIR}/llm/{sha256}.txt` per call. Callers pass `provider=` (one
  of `anthropic_direct`, `anthropic_bedrock`, `openai_direct`,
  `azure_openai`) and a provider-native `model=`; per-vendor SDK handling
  lives in [`src/llm/providers/`](src/llm/providers/).
- **Citation gateway.** Every regulatory citation goes through
  [`src/corpus/loader.py`](src/corpus/loader.py). Never hardcode regulation
  text in prompts or code. Citations resolve against the **pinned local
  corpus**, not the eCFR MCP — see "MCP" section below.
- **Prompt versioning.** Prompts are versioned strings under
  [`src/llm/prompts/`](src/llm/prompts/). Bump `PROMPT_VERSION` on any text
  change.
- **Vocabulary.** *exempt*, *expedited*, *convened*, *minimal risk*,
  *greater than minimal risk*. Never *no risk* / *high risk*.
- **"IRB application"** means the institutional partner's actual
  application form, not HRP-503. HRP-503 is a *protocol* template.

## Letters: draft, never issue

Every determination letter, jurisdictional letter, and PI communication is
a **draft** until the analyst confirms via an explicit UI action. The
audit trail records both the draft creation and the analyst's confirmation
as separate `audit_events` rows. There is no code path that exports or
sends a letter without a confirmation event in the DB.

This rule extends to MVP and forever:

- `src/letters/generator.py` writes `determination_letters` rows with
  `confirmed_at = null`.
- An export endpoint refuses to render an unconfirmed letter to PDF/DOCX.
- The Stage 5 UI surfaces the confirm action explicitly; auto-confirm is
  not allowed.

## eCFR MCP: refresh-only

The system uses an [eCFR MCP server](https://github.com/1102tools/federal-contracting-mcps/tree/main/servers/ecfr-mcp)
(`uvx ecfr-mcp`) for **corpus refresh and change detection only**. It is
**not** in any runtime hot path:

- The Anthropic Messages API is **not** given access to MCP tools. The
  LLM tool surface during reviews is fixed and deterministic.
- Stage 2 gates, Stage 4 checks, Stage 5 letters, Stage 6 amendments all
  read the **pinned local corpus** under `corpus/cfr_45_46/` directly.
- MCP is invoked in two non-runtime contexts:
  - `make refresh-corpus` — operator-driven corpus refresh
  - `make verify-corpus-current` — drift check (informational only)
- Drift is **never failing**. The system runs normally on
  drifted-but-still-valid corpus until a maintainer runs `make
  refresh-corpus`.

If you find yourself wanting to call the MCP from a runtime path, stop
and reconsider — that's a design.md §13 violation.

## Frontend conventions

- **Stack:** React 18 + TypeScript + Vite + Tailwind + shadcn/ui.
  TanStack Query for server state. No Redux.
- **Layout:** All app code under `frontend/src/`. shadcn primitives under
  `frontend/src/components/ui/` (copy-pasted, owned in repo). App-specific
  compound components under `frontend/src/components/`.
- **Vocabulary discipline at the component layer.** A `<RiskLevel>` prop
  type accepts only `"minimal" | "greater_than_minimal"`. A
  `<DeterminationOutcome>` accepts only the seven enum values from
  `determinations.outcome`. The TypeScript compiler enforces vocabulary.
- **Type generation:** `npm run gen:api` runs `openapi-typescript`
  against `http://localhost:8000/openapi.json` →
  `frontend/src/api/types.gen.ts`. Re-run after backend Pydantic model
  changes.
- **No HTML responses from FastAPI.** Backend is JSON-only; the React
  app + a static-files mount cover everything else.
- **PDFs:** Use `react-pdf` for source-document highlighting in Stage 4.
  Never embed regulation text in components — fetch it via the API
  (which proxies the corpus loader).

## Hard constraints (design.md §3.3)

Wired into code, not prompt-discipline:

1. **No hallucinated regulatory citations.** `python -m
   corpus.check_mapping validate` exits non-zero on any unresolved
   citation; same logic runs in the pytest suite.
2. **No finding without paired evidence.** Schema enforces excerpt +
   citation.
3. **No automated determination.** Multiple HITL gates: jurisdictional
   gate decisions (R3), triage classification (R4), finding
   dispositions (R5), determination outcome (R6), letter confirmation
   (R6).
4. **All LLM calls audit-logged.**
5. **Vocabulary discipline.**
6. **Letters are drafts until confirmed.**
7. **Stage applicability is tracked, not implicit.** Recording
   `not_applicable` is required when a stage is short-circuited.

## Test fixtures

- Binary fixtures (`*.pdf`, `*.docx`) are gitignored.
- Each fixture directory tracks `README.md` (source URLs, role of each
  file) and `CHECKSUMS.txt` (SHA-256).
- `make fixtures` re-downloads everything fresh and verifies checksums.
- The corpus itself (`corpus/cfr_45_46/`) is **committed text**,
  refreshable via [`scripts/refresh_corpus.py`](scripts/refresh_corpus.py)
  (which uses the eCFR MCP).

## Test isolation

[`tests/conftest.py`](tests/conftest.py) has an autouse fixture
`isolated_database` that gives every test its own temp SQLite file and
`STORAGE_DIR`, applies all alembic migrations, and resets the engine
after. The dev DB at `./irb_explorer.db` is never touched by the suite.

## Pipeline orchestration

[`src/pipeline.py`](src/pipeline.py) (moved from `src/web/pipeline.py`
during R1) provides `parse_and_deidentify` plus the new short-circuit
helpers for the applicability model. Runs as a FastAPI BackgroundTask;
swaps to Arq at R8.

When you add a stage transition (any code path that flips
`submission_stages.applicability`), record an `audit_events` row with
`event_type` namespaced under the stage (e.g. `juris.gate_decided`,
`triage.classified`, `determination.outcome_chosen`,
`stage.applicability_short_circuit`, `stage.applicability_override`).

## When to leave a marker

When you encounter behavior that depends on an open dependency
(design.md §10 + §10 extensions in SME_ROADMAP.md), leave a `# OPEN:
<which question>` comment instead of guessing. Examples already in the
tree:

- `src/parsing/vision_fallback.py` — `NotImplementedError` until LLM
  client exercise.
- `corpus/ohrp_guidance/README.md` — empty pending SME selection (Q6).

## Common operations

```bash
make install                     # one-time per clone
make fixtures                    # idempotent; verifies checksums
make refresh-corpus              # operator-driven; uses eCFR MCP
make verify-corpus-current       # drift check (informational only)
make db-upgrade                  # alembic upgrade head
make dev                         # uvicorn reload on :8000
cd frontend && npm run dev       # Vite on :5173 (proxies /api to :8000)
make test                        # full Python suite
cd frontend && npm run typecheck # frontend type check

PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
```

## Files Claude Code should not touch without confirmation

- `corpus/cfr_45_46/*.md` — committed regulatory text. Refresh via
  `make refresh-corpus`, never hand-edit. SME owns content review.
- `corpus/check_to_section.yaml` — product knowledge owned by the SME.
  Code changes are fine; *citation list* changes need SME sign-off.
- `corpus/cfr_45_46/_meta.yaml` — corpus pin date. Updated by
  `scripts/refresh_corpus.py` only.
- `design.md` — architectural source of truth. Update only when scope
  or conventions change, with a reason. Bump revision history at top.
- `SME_REVIEW.md`, `SME_ROADMAP.md` — versioned for SME review cycles.
  Mark version bumps explicitly.
- `src/letters/templates/*.md` — letter copy is SME-owned. Engineering
  edits the slot syntax; SMEs edit the prose.
