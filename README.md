# IRB Explorer

Deterministic 6-stage pre-review pipeline for IRB submissions: parse,
de-identify, run jurisdictional gates, classify the review pathway, walk
the regulatory criteria, capture the determination outcome, and oversee
the study post-approval.

The system is **advisory, not determinative.** Every finding traces back
to specific document text and a specific regulatory section. Letters are
**drafts** until the analyst confirms. The analyst owns every transition.

See [design.md](design.md) for the full design.
See [SME_REVIEW.md](SME_REVIEW.md) for the cited regulatory write-up the
IRB SMEs are validating.
See [SME_ROADMAP.md](SME_ROADMAP.md) for the SME-facing rebuild walkthrough
(Phases R1–R8).
See [DEMO.md](DEMO.md) for the demo + video-recording guide.

## Status

Mid-rebuild (v0.2). Phases R1 and R2 are shipped and the Stage 3
jurisdictional-gate prompts and all six letter templates exist as v1
drafts pending SME review. R3 wires those drafts into a runtime once
the SMEs sign off on the language.

| Phase | What lands | Status |
|-------|------------|--------|
| v0.1 Phase 1–3 | Walking skeleton + corpus + de-id | ✅ shipped |
| **R1** | Doc + scaffold realignment + MCP wiring + frontend skeleton | ✅ shipped |
| **R2** | JSON API for existing capabilities + IntakePanel | ✅ shipped |
| Gate prompts + letter drafts | 3 jurisdictional prompts + 6 letter templates | ✅ drafted (SME review pending) |
| **R3** | Stage 2 — Jurisdictional Determinations + short-circuit runner | ⛔ blocked on SME sign-off |
| R4 | Stage 3 — Triage & Classification | planned |
| R5 | Stage 4 — Review (§ 46.111 walk + exempt + expedited) | planned |
| R6 | Stage 5 — Determination + PI revision loop + letter generator | planned |
| R7 | Stage 6 — Post-Approval Oversight | planned |
| R8 | Hardening + Auth + Deploy | planned |

**42 tests passing.** `45 CFR 46` corpus pinned to the **eCFR
2026-04-28 snapshot** (49 sections across Subparts A–E, refreshed via
the eCFR MCP, corpus version 0.2.0). 13 v0.1 review checks + 3 new
jurisdictional gates = **16 checks** mapped to citations, all verified
to resolve.

## Quick Start

```bash
make install                     # creates .venv, installs deps + spaCy model
make fixtures                    # downloads + verifies fixture PDFs
make refresh-corpus              # pulls 45 CFR 46 from eCFR MCP (one-time)
make db-upgrade                  # applies alembic migrations 0001 → 0005
make dev                         # FastAPI on http://127.0.0.1:8000

# In a second terminal:
cd frontend && npm install
npm run dev                      # Vite + React on http://127.0.0.1:5173
```

The React app on `:5173` proxies `/api/*` and `/healthz` to FastAPI on
`:8000`. Use `:5173` as the user-facing URL during development.

Run tests:

```bash
make test                                     # backend (~30–80s depending on Docling cache)
cd frontend && npm run typecheck              # frontend
```

Validate the regulatory citation registry:

```bash
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
# → OK — 22 citations across 13 checks all resolve.
```

Check for upstream regulatory drift (informational only):

```bash
make verify-corpus-current
# → pinned: 2026-04-28
#   latest: 2026-04-28
#   drift:  none
```

Smoke-test the eCFR MCP server reachability (used when preparing a
refresh PR):

```bash
make verify-mcp
# → OK — pin=2026-04-28, 46.111 heading '§ 46.111 Criteria…', 17 paragraphs.
```

## Layout

```
src/                  Python source (flat layout — no nested package dir)
  app.py              FastAPI factory (mounts JSON API + frontend dist when SERVE_FRONTEND=True)
  config.py           Pydantic Settings
  pipeline.py         Background-task orchestration + stage applicability rules
  db/                 SQLAlchemy models + session (Submission, Document, LLMCall,
                      AuditEvent, SubmissionStage)
  ingest/             Upload + storage helpers
  parsing/            Docling parser + Schedule of Assessments detector
  deidentify/         Presidio + LLM verification with API-error fallback
  corpus/             Section-keyed loader + check-to-section validator
  llm/                Single Anthropic gateway (audit-logged) + versioned prompts
    prompts/
      phi_verification.py                  v1 (shipped)
      jurisdictional_is_research.py        v1-draft (Gate A — SME pending)
      jurisdictional_human_subjects.py     v1-draft (Gate B — SME pending)
      jurisdictional_institution_engaged.py v1-draft (Gate C — SME pending)
  audit/              Append-only event log
  ecfr_mcp/           eCFR MCP client (refresh + drift-check only — never runtime)
  api/                JSON API routes (R2: submissions; R3+ adds jurisdictional/triage/…)
  letters/            Letter generator (R6) + 6 v1-draft templates
    templates/        not_research, nhsr, not_engaged, approved, contingent,
                      deferred_disapproved (all SME pending)
  jurisdictional/     Stage 2 runner (R3, empty)
  triage/             Stage 3 classifier (R4, empty)
  review/             Stage 4 — exempt / expedited / full_board pathways (R5, empty)
  determination/      Stage 5 — outcome workflow + PI revision loop (R6, empty)
  postapproval/       Stage 6 — CR / amendment / AE handlers (R7, empty)
  web/                Static-files mount only (Jinja templates retired in R1)

frontend/             React + Vite + TypeScript + Tailwind + shadcn/ui
  src/pages/          DashboardPage, SubmissionPage
  src/components/     StageStepper, IntakePanel
  src/components/ui/  shadcn/ui primitives — Button, Card (owned in repo)
  src/api/            generated types.gen.ts + typed fetch client
  src/hooks/          useSubmissions, useSubmission, useCreateSubmission

corpus/               Pinned regulatory corpus (committed text)
  cfr_45_46/          49 section files, frontmatter-keyed
  cfr_45_46/_meta.yaml  eCFR snapshot pin date (currently 2026-04-28)
  ohrp_guidance/      empty pending SME selection (R3 Gate C blocker)
  check_to_section.yaml  hand-authored review-check → CFR section map
  REFRESH_LOG.md      most recent refresh report (added/changed/unchanged)
  VERSION             corpus semver (currently 0.2.0)

scripts/
  fetch_fixtures.py        re-downloads fixture PDFs (idempotent, checksum-verified)
  refresh_corpus.py        pulls 45 CFR 46 via eCFR MCP and writes per-section markdown
  verify_corpus_current.py drift check against latest eCFR snapshot
  verify_mcp.py            smoke test of the eCFR MCP server

alembic/              DB migrations (0001 init → 0005 submission_stages)
tests/                Pytest suite + fixtures (PDF binaries gitignored)
  api/                JSON API shape tests
  corpus/             loader + check-mapping validator
  deidentify/         Presidio + LLM verification (stubbed Anthropic)
  letters/            Letter template + jurisdictional prompt structure guards
  parsing/            Docling parser baseline
```

The distribution name is `irb_explorer` (declared in `pyproject.toml`
only). Modules under `src/` are imported as their directory names —
`from db.session import ...`, `from corpus.loader import ...`, `from
llm.client import ...`, `from ecfr_mcp.ecfr import ...`.

## Pipeline at a glance

```
Stage 1 Intake
  Upload (multipart POST /api/submissions)
  → Parse (Docling primary; vision fallback stubbed)
  → De-identify (Presidio + LLM verification, API-error fallback)
                │
                ▼
Stage 2 Jurisdictional Determinations         (gates drafted, runner R3)
  Gate A: Is it research?      → No: short-circuit + draft "Not Research" letter
  Gate B: Human subjects?      → No: short-circuit + draft NHSR letter
  Gate C: Institution engaged? → No: short-circuit + draft "Not Engaged" letter
                │
                ▼
Stage 3 Triage & Classification (HITL)         (R4)
  Exempt | Expedited | Full Board + Subpart B/C/D flags
                │
                ▼
Stage 4 Review                                 (R5)
  Pathway-specific: exempt / expedited / full_board (walks § 46.111)
  Findings workspace with source-document highlighting
                │
                ▼
Stage 5 Determination (HITL)                   (R6)
  Approved | Contingent (→ PI revision loop) | Deferred | Disapproved
  Letter drafted; analyst confirms before issuance
                │
                ▼
Stage 6 Post-Approval Oversight                (R7)
  Continuing Review · Amendments · Adverse Events (linked to parent submission)
```

Stages are **applicability-tagged** — see [design.md §5.13](design.md).
Every state transition writes an `audit_events` row. Every LLM call
writes an `llm_calls` row plus full input/output blobs to
`data/llm/{sha256}.txt`.

## Configuration

Set via environment variables or a `.env` file at the repo root:

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATABASE_URL` | `sqlite:///./irb_explorer.db` | SQLAlchemy URL. Postgres at R8. |
| `STORAGE_DIR` | `./data` | Originals, parsed JSON, deidentified JSON, LLM blobs. |
| `ANTHROPIC_API_KEY` | _(required for LLM verification)_ | Anthropic API key. |
| `PHI_LLM_VERIFICATION_ENABLED` | `True` | Set to `False` to ship Presidio-only. |
| `PHI_VERIFICATION_MODEL` | `claude-sonnet-4-6` | Model for the de-id verification pass. |
| `SERVE_FRONTEND` | `False` | If `True`, FastAPI serves `frontend/dist/` at `/`. |

> **Note:** if a stale `ANTHROPIC_API_KEY` is exported in your shell rc
> (e.g. `~/.bashrc`), pydantic-settings prefers the env var over `.env`.
> See `DEMO.md` troubleshooting if you see a 401 from the live LLM
> verification path despite a valid key in `.env`.

## API surface (R2 shipped)

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/healthz` | Liveness probe |
| `GET` | `/openapi.json` | OpenAPI spec (used by `npm run gen:api`) |
| `POST` | `/api/submissions` | Multipart upload; returns 201 with summary |
| `GET` | `/api/submissions` | List, newest first |
| `GET` | `/api/submissions/{id}` | Full detail (documents + 6 stage rows + status) |

R3+ adds JSON routes per stage (`/api/submissions/{id}/jurisdictional/{gate}`,
`/api/submissions/{id}/triage`, `/api/findings/{id}`, etc.).

## Hard constraints (design.md §3.3)

These are wired into code, not relying on prompt discipline alone:

- No hallucinated regulatory citations — `python -m
  corpus.check_mapping validate` is part of the test suite.
- No finding without paired evidence (source excerpt + regulation
  section).
- No automated determination — multiple HITL gates plus letter
  confirmation.
- All LLM calls audit-logged through `src/llm/client.py`.
- Vocabulary discipline: *exempt, expedited, convened, minimal risk,
  greater than minimal risk*. Never *no risk* / *high risk*. Enforced
  in CI via the letter-template structure tests.
- **Letters are drafts until confirmed.**
- **The eCFR MCP is refresh-only — never in the runtime hot path.**

## Testing

```bash
make test                                          # full Python suite (42 tests)
PYTHONPATH=src .venv/bin/pytest tests/api          # JSON API shape (~4s)
PYTHONPATH=src .venv/bin/pytest tests/corpus       # corpus only (~0.2s)
PYTHONPATH=src .venv/bin/pytest tests/deidentify   # de-id (~25s, stubbed Anthropic)
PYTHONPATH=src .venv/bin/pytest tests/letters      # template + prompt structure (~1s)
PYTHONPATH=src .venv/bin/pytest tests/parsing      # Docling parse (~20s warm, ~90s cold)
cd frontend && npm run typecheck                   # frontend types
```

Test isolation: every test gets a fresh SQLite file and storage dir via
the autouse `isolated_database` fixture in `tests/conftest.py`. The dev
DB at `./irb_explorer.db` is never touched by the suite.

## Open dependencies (rebuild)

See [design.md §10](design.md) and
[SME_ROADMAP.md](SME_ROADMAP.md). The rate-limiting unblockers right
now:

1. **SME sign-off on the 3 jurisdictional gate prompts** — blocks R3.
2. **SME sign-off on the 6 letter templates** — blocks R3 (jurisdictional
   letters) and R6 (determination letters).
3. **OHRP guidance scope (engagement)** — blocks R3 Gate C citation.
4. **Partner application form** — blocks R3+ extraction quality (and R4+).
5. **Per-check prompt language sign-off** — blocks R5.
6. **Severity rubric** — blocks R5.

(1) and (2) are the highest-priority items; the drafts for both are in
the repo today and ready for SME review.
