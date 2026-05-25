# IRB Explorer

Deterministic 6-stage pre-review pipeline for IRB submissions: parse,
de-identify, run jurisdictional gates, classify the review pathway, walk
the regulatory criteria, capture the determination outcome, and oversee
the study post-approval.

The system is **advisory, not determinative.** Every finding traces back
to specific document text and a specific regulatory section. Letters are
**drafts** until the analyst confirms. The analyst owns every transition.

See [design.md](design.md) for the full design.
See [SME_REVIEW.md](SME_REVIEW.md) for the cited regulatory write-up plus
the new v0.4 governance topics (branding extraction policy, auth +
retention + multi-provider LLM) the SMEs are validating.
See [SME_ROADMAP.md](SME_ROADMAP.md) for the SME-facing rebuild walkthrough
(Phases R1–R8).
See [DEMO.md](DEMO.md) for the demo + video-recording guide.

## Status

Phases **R1, R2, and most of R8 (auth + admin + retention + deploy infra)**
have shipped. R3 is staged behind SME sign-off on the jurisdictional
prompts and letter drafts. The latest substantive landing is the
**adaptive institution branding** feature (PR #2): a setup wizard at
`/admin/brand` extracts colors, typography, and logo from the
institution's website via a hybrid scraper + Claude vision pass,
WCAG-AA-enforced, then themes the entire UI from the confirmed kit.

| Phase | What lands | Status |
|-------|------------|--------|
| v0.1 Phase 1–3 | Walking skeleton + corpus + de-id | ✅ shipped |
| **R1** | Doc + scaffold realignment + MCP wiring + frontend skeleton | ✅ shipped |
| **R2** | JSON API for existing capabilities + IntakePanel + Study layer + multi-doc intake | ✅ shipped |
| Gate prompts + letter drafts | 3 jurisdictional prompts + 6 letter templates | ✅ drafted (SME review pending) |
| **R3** | Stage 2 — Jurisdictional Determinations + short-circuit runner | ⛔ blocked on SME sign-off |
| R4 | Stage 3 — Triage & Classification (7 review types) | planned |
| R5 | Stage 4 — Review (§ 46.111 walk + exempt + expedited + required-docs matrix) | planned |
| R6 | Stage 5 — Determination + PI revision loop + letter generator | planned |
| R7 | Stage 6 — Post-Approval Oversight (CR / Amendment / RNI) | planned |
| **R8 (partial)** | Auth + admin panel + retention sweeper + multi-provider LLM + Dockerfile + GHA build-image | ✅ shipped early |
| **Branding** (cross-cut) | URL-driven institution-skin setup wizard | ✅ shipped |

**187 tests passing.** `45 CFR 46` corpus pinned to the **eCFR
2026-04-28 snapshot** (49 sections across Subparts A–E, refreshed via
the eCFR MCP, corpus version 0.2.0). 13 v0.1 review checks + 3 v0.2
jurisdictional gates = **16 checks** mapped to citations, all verified
to resolve.

## Quick Start

```bash
make install                     # creates .venv, installs deps + spaCy model
make fixtures                    # downloads + verifies fixture PDFs
make refresh-corpus              # pulls 45 CFR 46 from eCFR MCP (one-time)
make db-upgrade                  # applies alembic migrations 0001 → 0011
make dev                         # FastAPI on http://127.0.0.1:8000

# In a second terminal:
cd frontend && npm install
npm run dev                      # Vite + React on http://127.0.0.1:5173
```

The React app on `:5173` proxies `/api/*` to FastAPI on `:8000`. Use
`:5173` as the user-facing URL during development.

> **Heads-up:** the dev DB is **not** auto-migrated when you pull new
> code. If a route returns 500 with `no such table: ...`, run
> `make db-upgrade` against the dev DB.

Set up the institution brand (one-time, post-install):

```bash
BRAND_ADMIN_ENABLED=true make dev
# open http://127.0.0.1:5173/admin/brand, walk the wizard:
#   URL → extract → confirm tokens → live preview → confirm activation
```

Run tests:

```bash
make test                                     # backend (~70s; 187 tests)
cd frontend && npm run typecheck              # frontend
cd frontend && npm run build                  # production bundle (vite)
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

Check for institution-website branding drift (informational only):

```bash
make verify-brand-current
# Re-extracts from the active kit's source_url and diffs tokens.
# Writes brand.drift_detected (or brand.drift_check_clean) to audit_events.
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
  db/                 SQLAlchemy models + session (Study, Submission, Document, LLMCall,
                      AuditEvent, SubmissionStage, User, AppSetting, InstitutionBrand,
                      BrandKitVersion, BrandAsset)
  ingest/             Upload + storage helpers
  parsing/            Docling parser + Schedule of Assessments detector
  deidentify/         Presidio + LLM verification with API-error fallback
  corpus/             Section-keyed loader + check-to-section validator
  llm/                Multi-provider LLM gateway (audit-logged) + versioned prompts
    client.py         call() + call_vision() entry points
    providers/        anthropic_p.py + openai_p.py + base Protocol
    prompts/
      phi_verification.py                  v1 (shipped)
      jurisdictional_is_research.py        v1-draft (Gate A — SME pending)
      jurisdictional_human_subjects.py     v1-draft (Gate B — SME pending)
      jurisdictional_institution_engaged.py v1-draft (Gate C — SME pending)
      brand_extract.py                     v1 (used by branding pipeline)
  audit/              Append-only event log
  auth/               OIDC sign-in, session lifecycle, oidc.py
  api/                JSON API routes (R2: studies + submissions; v0.3.x: auth, admin, health)
    admin/            Admin panel endpoints — auth/storage/llm/retention settings
    auth.py           OIDC sign-in / callback / sign-out
    health.py         /api/healthz
    studies.py        Study CRUD + document upload
    submissions.py    Submission CRUD
  branding/           Institution-skin extraction pipeline
    extractor.py      Playwright headless render
    scraper.py        DOM/CSS/manifest scraping (no network, no browser)
    palette.py        Screenshot k-means dominant color sampling
    contrast.py       WCAG-AA math + hue-preserving substitute generator
    pipeline.py       extract_and_score() orchestration
    assets.py         Content-addressed asset writer
    css.py            BrandKit → :root CSS variable block renderer
    models.py         Pydantic BrandKit, FontRef, BrandKitCandidates
  ecfr_mcp/           eCFR MCP client (refresh + drift-check only — never runtime)
  letters/            Letter generator (R6) + 6 v1-draft templates
    templates/        not_research, nhsr, not_engaged, approved, contingent,
                      deferred_disapproved (all SME pending)
  jurisdictional/     Stage 2 runner (R3, empty)
  triage/             Stage 3 classifier (R4, empty)
  review/             Stage 4 — exempt / expedited / full_board pathways (R5, empty)
  determination/      Stage 5 — outcome workflow + PI revision loop (R6, empty)
  postapproval/       Stage 6 — CR / amendment / RNI handlers (R7, empty)
  retention/          Scheduled sweeper + tombstones for documents and llm_calls
  settings/           Fernet-encrypted runtime config store
  web/                Static-files mount + brand_routes.py
    brand_routes.py   /api/brand/active + /api/admin/brand/* endpoints

frontend/             React + Vite + TypeScript + Tailwind + shadcn/ui
  src/pages/          DashboardPage, NewStudyPage, StudyPage, AdminPage,
                      admin/BrandSetupPage
  src/components/     StageStepper, DocumentsPanel, ThemeProvider,
                      BrandLogo, OrgName
  src/components/ui/  shadcn/ui primitives — Button, Card, Input, Label,
                      Select, Tabs (owned in repo)
  src/api/            generated types.gen.ts + typed fetch client + admin.ts
  src/hooks/          useStudies, useAdmin, useBrand, useBrandExtract
  src/lib/            applyKit (CSS variable injection) + contrast (client-side)

corpus/               Pinned regulatory corpus (committed text)
  cfr_45_46/          49 section files, frontmatter-keyed
  cfr_45_46/_meta.yaml  eCFR snapshot pin date (currently 2026-04-28)
  ohrp_guidance/      empty pending SME selection (R3 Gate C blocker)
  check_to_section.yaml  hand-authored review-check → CFR section map
  document_requirements.yaml  7-review-type × 12-document-kind matrix (v0.3)
  REFRESH_LOG.md      most recent refresh report
  VERSION             corpus semver

scripts/
  fetch_fixtures.py        re-downloads fixture PDFs (idempotent, checksum-verified)
  refresh_corpus.py        pulls 45 CFR 46 via eCFR MCP
  verify_corpus_current.py drift check against latest eCFR snapshot
  verify_brand_current.py  re-extracts active brand kit's source_url and diffs
  verify_mcp.py            smoke test of the eCFR MCP server

alembic/              DB migrations (0001 init → 0011 retention_tombstones)

tests/                Pytest suite + fixtures (187 tests; PDF binaries gitignored)
  api/                JSON API shape tests + admin/
  auth/               OIDC + session lifecycle
  branding/           Pydantic models, scraper, palette, contrast, pipeline,
                      brand routes (incl. AA refusal), rollback
  corpus/             loader + check-mapping validator
  deidentify/         Presidio + LLM verification (stubbed Anthropic)
  ingest/             upload + storage
  letters/            Letter template + jurisdictional prompt structure guards
  llm/                multi-provider tests
  parsing/            Docling parser baseline
  retention/          sweeper + tombstones
  settings/           encrypted store round-trip

.github/workflows/build-image.yml   multi-arch (amd64+arm64) Docker build,
                                    push to GHCR, cosign sign on tag pushes
Dockerfile                          3-stage build (frontend → python → runtime).
                                    CPU-only torch (no CUDA bundled).
docker-compose.yml                  local dev composition
docker-compose.cloud.yml            cloud reference composition
Caddyfile                           edge proxy template
docs/deploy/                        deployment runbook + setup notes
```

The distribution name is `irb_explorer` (declared in `pyproject.toml`
only). Modules under `src/` are imported as their directory names —
`from db.session import ...`, `from corpus.loader import ...`, `from
llm.client import ...`, `from branding.pipeline import ...`.

## Pipeline at a glance

```
Stage 1 Intake
  Study Created (draft)
  → Documents Attached (1..N, 12 kinds)
  → Submit for Review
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
  7 review types: Exempt / Expedited (Other|Drug|Device) / Convened (Other|Drug|Device)
                │
                ▼
Stage 4 Review                                 (R5)
  Required-docs check vs corpus/document_requirements.yaml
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
  Continuing Review · Amendments · Reportable New Information (RNI)
  (each is a child submission linked to the parent study)
```

Stages are **applicability-tagged** — see [design.md §5.13](design.md).
Every state transition writes an `audit_events` row. Every LLM call
(including branding's vision call) writes an `llm_calls` row plus full
input/output blobs to `{STORAGE_DIR}/llm/{sha256}.txt`.

## Cross-cutting subsystems

### Adaptive institution branding (`/admin/brand`)

A four-step wizard extracts and applies the institution's brand identity:

1. **URL** — institution's main website + optional brand-guidelines URL.
2. **Extract** — Playwright headless render → DOM/CSS scraper →
   screenshot k-means palette → Claude vision call → WCAG-AA contrast
   check. Audit-logged at every step.
3. **Confirm tokens** — analyst chooses among candidate primary/
   secondary/accent colors, headline + body fonts, radius/density.
   Failing-AA tokens must be replaced before the wizard advances.
   "Custom hex" is itself contrast-checked on entry.
4. **Live preview + confirm** — actual chrome rendered with the draft
   kit; on Confirm the server re-runs the AA check, flips
   `institution_brand.active_version_id` atomically, and the
   `ThemeProvider` re-fetches.

Brand kits are **versioned + rollback-able** — every extraction creates
a new `brand_kit_versions` row; `POST /api/admin/brand/rollback/{id}`
flips the pointer back. Logos/fonts stored content-addressed in
`{STORAGE_DIR}/brand/{sha256}.{ext}`.

### Auth (OIDC) + users + roles

Every API route except `/api/healthz` requires a session. Until the
institution's IdP is wired, the bundled Authentik broker is the default;
configured via the admin panel → Auth tab. The user record carries
`subject_id` (OIDC `sub`), `email`, `display_name`, `institution`, and
`role ∈ {user, admin}`. Admin role is required for `/api/admin/*`
and `/admin/brand`.

### Admin panel — 5 tabs

`/admin` (admin-role only) exposes runtime configuration through a
Fernet-encrypted settings store:

1. **Auth** — OIDC issuer, client id, secret (sealed), mode toggle.
2. **Storage** — local vs S3-compatible backend, bucket, credentials.
3. **LLM** — provider + model per call type (de-id, vision,
   jurisdictional, etc.).
4. **Retention** — sweep cadence + per-kind retention windows.
5. **Users** — list, role updates.

### Retention sweeper

Scheduled deletion of `documents` and `llm_calls` rows that have
exceeded the active retention window. Sweep writes a tombstone
(`retention_purged_at` timestamp) on each affected row instead of
deleting; blob files in `{STORAGE_DIR}/` are removed. Every sweep is
audit-logged. See `src/retention/sweeper.py`.

### Multi-provider LLM gateway

`src/llm/client.py:call(...)` accepts a `provider` argument and uses
the adapter at `src/llm/providers/{anthropic_p,openai_p}.py`. Supported
provider names: `anthropic_direct`, `anthropic_bedrock`,
`anthropic_vertex`, `openai_direct`, `azure_openai`. The audit log
captures `provider` on every `llm_calls` row, so de-id, jurisdictional,
and branding calls can each use a different provider/model if the
institution requires it (e.g. PHI must stay on Bedrock under BAA but
non-PHI brand extraction can hit anthropic_direct).

`call_vision(...)` is the multipart variant used by the branding
pipeline; same audit path.

## Configuration

Set via environment variables, a `.env` file at the repo root, or the
admin panel (encrypted settings table).

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATABASE_URL` | `sqlite:///./irb_explorer.db` | SQLAlchemy URL. Postgres at R8. |
| `STORAGE_DIR` | `./data` | Originals, parsed JSON, de-identified JSON, LLM blobs, brand assets. |
| `ANTHROPIC_API_KEY` | _(required for LLM verification)_ | Anthropic API key (or AWS/GCP creds for Bedrock/Vertex). |
| `OPENAI_API_KEY` | _(required if any `openai_*` provider is selected)_ | OpenAI / Azure OpenAI key. |
| `PHI_LLM_VERIFICATION_ENABLED` | `True` | Set to `False` to ship Presidio-only. |
| `PHI_VERIFICATION_MODEL` | `claude-sonnet-4-6` | Default model for the de-id verification pass. |
| `BRAND_ADMIN_ENABLED` | `False` | Temporary gate on the `/admin/brand` wizard until admin-role check supplants it (OPEN-B1). |
| `SERVE_FRONTEND` | `False` | If `True`, FastAPI serves `frontend/dist/` at `/`. |
| `SETTINGS_ENCRYPTION_KEY` | _(required when settings store is used)_ | Base64 Fernet key for the encrypted settings table. |

> **Note:** if a stale `ANTHROPIC_API_KEY` is exported in your shell rc
> (e.g. `~/.bashrc`), pydantic-settings prefers the env var over
> `.env`. See `DEMO.md` troubleshooting if you see a 401 from the live
> LLM verification path despite a valid key in `.env`.

## API surface

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/api/healthz` | Liveness probe (unauthenticated) |
| `GET` | `/openapi.json` | OpenAPI spec |
| **Auth** | | |
| `GET` | `/api/auth/signin` | Initiate OIDC flow |
| `GET` | `/api/auth/callback` | OIDC callback handler |
| `POST` | `/api/auth/signout` | Clear session |
| `GET` | `/api/auth/me` | Current user |
| **Studies + Submissions** (R2) | | |
| `POST` | `/api/studies` | Create draft study |
| `GET` | `/api/studies` | List, newest first |
| `GET` | `/api/studies/{id}` | Detail (documents + submissions + 6 stage rows) |
| `POST` | `/api/studies/{id}/documents` | Multipart upload, returns 201 |
| `POST` | `/api/studies/{id}/submit` | Stage 1 → Stage 2 transition |
| **Brand** | | |
| `GET` | `/api/brand/active` | Active kit + CSS variable block + logo_url |
| `GET` | `/api/brand/assets/{sha256}` | Asset bytes |
| `POST` | `/api/admin/brand/extract` | Run extraction pipeline |
| `GET` | `/api/admin/brand/extract/{version_id}` | Status + candidates |
| `POST` | `/api/admin/brand/version/{id}/confirm` | Activate (server re-checks AA) |
| `GET` | `/api/admin/brand/versions` | List for rollback UI |
| `POST` | `/api/admin/brand/rollback/{id}` | Flip pointer back |
| **Admin** | | |
| `GET / PUT` | `/api/admin/settings/{auth,storage,llm,retention}` | Encrypted runtime config |
| `GET` | `/api/admin/users` | List users |
| `PATCH` | `/api/admin/users/{id}/role` | Promote / demote |
| `POST` | `/api/admin/retention/sweep` | Run retention sweep on demand |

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
- All LLM calls audit-logged through `src/llm/client.py`, including
  vision calls for branding extraction.
- Vocabulary discipline: *exempt, expedited, convened, minimal risk,
  greater than minimal risk, RNI*. Never *no risk*, *high risk*, or
  *Adverse Event*. Enforced in CI via the letter-template structure
  tests.
- **Letters are drafts until confirmed.**
- **Brand kits are drafts until confirmed** — server re-runs WCAG-AA
  on confirm; failing kits return 422.
- **The eCFR MCP is refresh-only — never in the runtime hot path.**

## Testing

```bash
make test                                          # full suite (~70s; 187 tests)
PYTHONPATH=src .venv/bin/pytest tests/api          # JSON API + auth + admin shape
PYTHONPATH=src .venv/bin/pytest tests/branding     # extractor + AA + confirm flow
PYTHONPATH=src .venv/bin/pytest tests/corpus       # corpus only (~0.2s)
PYTHONPATH=src .venv/bin/pytest tests/deidentify   # de-id (~25s, stubbed Anthropic)
PYTHONPATH=src .venv/bin/pytest tests/letters      # template + prompt structure (~1s)
PYTHONPATH=src .venv/bin/pytest tests/parsing      # Docling parse (~20s warm, ~90s cold)
PYTHONPATH=src .venv/bin/pytest tests/retention    # sweeper + tombstones
PYTHONPATH=src .venv/bin/pytest tests/settings     # encrypted store round-trip
cd frontend && npm run typecheck                   # frontend types
```

Test isolation: every test gets a fresh SQLite file and storage dir via
the autouse `isolated_database` fixture in `tests/conftest.py`. The dev
DB at `./irb_explorer.db` is never touched by the suite — but it also
isn't auto-migrated, so run `make db-upgrade` after pulling new code.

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
7. **Retention policy** — sweeper code shipped; SMEs validate the
   per-kind retention windows.
8. **Multi-provider acceptance** — SMEs and privacy office confirm which
   providers are acceptable under the institution's BAA.
9. **Branding extraction policy** — SMEs confirm the vision-LLM-on-public-
   institution-website pattern is acceptable.

(1) and (2) are still the highest-priority items; drafts for both are in
the repo ready for SME review.
