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
the governance topics the SMEs have validated (branding extraction
policy, auth + retention + multi-provider LLM) and the v0.5 signal
substrate — the second cross-cutting subsystem alongside branding,
carrying content-free cross-institutional telemetry.
See [SME_ROADMAP.md](SME_ROADMAP.md) for the SME-facing rebuild walkthrough
(Phases R1–R8).
See [DEMO.md](DEMO.md) for the demo + video-recording guide.

## Status

**Stages 1–5 are built.** Phases R1, R2, R3 (Stage 2 jurisdictional
gates), R4 (Stage 3 triage + retention re-anchor), R5 (Stage 4 review
runner), **R6 (Stage 5 determination + PI letters + the Contingent
revision loop)**, most of R8 (auth + admin + retention + deploy infra),
the **adaptive institution branding** cross-cut, and the **v0.5 signal
substrate** have all shipped. Also shipped: a **standalone signed/notarized
macOS desktop app** (double-click, embedded SQLite, first-run key setup),
on-demand **ML packs** (admin Components tab), and an **in-app docs viewer**
(`/docs`). Only R7 (Stage 6 post-approval) remains. The branding feature
adds a setup wizard at `/admin/brand` that extracts colors, typography,
and logo from the institution's website via a hybrid scraper + Claude
vision pass, WCAG-AA-enforced, then themes the entire UI from the
confirmed kit.

| Phase | What lands | Status |
|-------|------------|--------|
| v0.1 Phase 1–3 | Walking skeleton + corpus + de-id | ✅ shipped |
| **R1** | Doc + scaffold realignment + MCP wiring + frontend skeleton | ✅ shipped |
| **R2** | JSON API for existing capabilities + IntakePanel + Study layer + multi-doc intake | ✅ shipped |
| **v0.5 signal substrate** | Content-free cross-institutional telemetry (`src/telemetry/`) + Signal admin tab | ✅ shipped (PR #11) |
| **R3** | Stage 2 — Jurisdictional Determinations + short-circuit runner | ✅ shipped (PR #13) |
| **R4** | Stage 3 — Triage & Classification (7 review types) + retention re-anchor | ✅ shipped (PR #14) |
| **R5** | Stage 4 — Review (§ 46.111 walk + exempt + expedited + required-docs check) | ✅ shipped (PR #15) |
| **R6** | Stage 5 — Determination + PI letter generator + Contingent revision loop | ✅ shipped |
| R7 | Stage 6 — Post-Approval Oversight (CR / Amendment / RNI) | planned |
| **R8 (partial)** | Auth + admin panel + retention sweeper + multi-provider LLM + Dockerfile + GHA build-image | ✅ shipped early |
| **Branding** (cross-cut) | URL-driven institution-skin setup wizard | ✅ shipped |
| **Desktop app** | Signed/notarized macOS `.app` + `.dmg` (uvicorn + WKWebView, embedded SQLite, first-run key setup) | ✅ shipped |
| **ML packs** | On-demand install of heavy ML components (admin Components tab; URL or local file) | ✅ shipped |
| **Docs viewer** | In-app `/docs` page rendering the usage docs | ✅ shipped |

**661 tests passing** (+ 1 pre-existing skip). `45 CFR 46` corpus
pinned to the **eCFR 2026-05-07 snapshot** (49 sections across Subparts
A–E, refreshed via the eCFR MCP, corpus version 0.5.0) plus 3
SME-approved OHRP guidance docs. 13 v0.1 review checks + 3 jurisdictional
gates = **16 checks** mapped to **25 citations**, all verified to
resolve.

## Quick Start

```bash
make install                     # creates .venv, installs deps + spaCy model
make fixtures                    # downloads + verifies fixture PDFs
make refresh-corpus              # pulls 45 CFR 46 from eCFR MCP (one-time)
make db-upgrade                  # applies alembic migrations 0001 → 0014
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
make test                                     # backend (~70s; 613 tests)
cd frontend && npm run typecheck              # frontend
cd frontend && npm run build                  # production bundle (vite)
```

Validate the regulatory citation registry:

```bash
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
# → OK — 25 citations across 16 checks all resolve.
```

Validate the signal suggestion catalog (v0.5):

```bash
PYTHONPATH=src .venv/bin/python -m telemetry.check_catalog validate
```

Check for upstream regulatory drift (informational only):

```bash
make verify-corpus-current
# → pinned: 2026-05-07
#   latest: 2026-05-07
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
# → OK — pin=2026-05-07, 46.111 heading '§ 46.111 Criteria…', 17 paragraphs.
```

## Desktop app: building the signed `.dmg`s (macOS)

The product also ships as a standalone macOS app (uvicorn + WKWebView,
embedded SQLite, first-run key setup). Because PyInstaller freezes for the
build host's CPU, **Apple Silicon and Intel need separate builds** — an
arm64 `.app` will not launch on an Intel Mac. The two builds intentionally
use **different tooling**, and arm64 is never held back to Intel's ceiling:

| Build | Toolchain | Dependency stack |
|-------|-----------|------------------|
| **arm64** (Apple Silicon, primary) | native `.venv` + `pyinstaller` | newest wheels (numpy 2.x, current everything) |
| **x86_64** (Intel) | Rosetta `.venv-x86` via [scripts/build_intel_app.sh](scripts/build_intel_app.sh) | x86-compatible locked stack (torch has no Intel-Mac wheel past 2.2.2, so it's pinned separately) |

### One command → both `.dmg`s on your Desktop

```bash
bash scripts/build_release_dmgs.sh
```

This builds **both arches concurrently**, and for each one:
**build → smoke-test the frozen app → codesign (inside-out) → notarize +
staple the app → build the `.dmg` → codesign + notarize + staple the
`.dmg`**, then copies the two finished images to `~/Desktop`:

- `IRB Explorer (Apple Silicon).dmg`
- `IRB Explorer (Intel).dmg`

arm64 is the **priority build**: if the Intel build fails, arm64 still
finishes and ships, and the script exits non-zero only if *arm64* failed.

Useful env knobs:

```bash
DEST_DIR=~/Desktop        # where the finished .dmgs land
ARCHES="arm64 x86_64"     # e.g. ARCHES=arm64 to build just Apple Silicon
SKIP_SIGN=1               # unsigned .dmgs for quick local testing (implies SKIP_NOTARIZE)
SKIP_NOTARIZE=1           # sign but skip the ~5–20 min Apple notary wait
REUSE_BUILD=1             # reuse an already-built dist/.app instead of rebuilding
SIGN_IDENTITY="Developer ID Application: … (TEAMID)"
NOTARY_PROFILE=irb-notary
```

### How signing / notarization / stapling works

The pipeline is driven by three committed artifacts, reused by the
release script and runnable standalone (both honor `APP_PATH`):

- [`entitlements.plist`](entitlements.plist) — hardened-runtime entitlements the bundled CPython needs.
- [`scripts/sign_app.sh`](scripts/sign_app.sh) — codesigns **inside-out**
  (every nested `.dylib`/`.so` and Mach-O first, then the main executable +
  bundle with entitlements + hardened runtime). Not `codesign --deep`,
  which Apple discourages and which mis-applies entitlements to nested code.
- [`scripts/notarize_app.sh`](scripts/notarize_app.sh) — zips the app,
  submits to Apple's notary service (`xcrun notarytool submit --wait`),
  then **staples** the ticket so the app opens offline with no Gatekeeper
  prompt. The submission zip is derived from `APP_PATH`, so arm64 + x86_64
  notarize in parallel without clobbering each other.

Run a single arch's app steps by hand:

```bash
APP_PATH="dist/IRB Explorer.app" bash scripts/sign_app.sh        # → Authority=Developer ID Application…, flags=0x10000(runtime)
APP_PATH="dist/IRB Explorer.app" bash scripts/notarize_app.sh    # → status: Accepted; "The staple and validate action worked!"
```

**One-time setup** (paid Apple Developer account, Developer ID cert set to
*Always Allow* in the login keychain, and a `notarytool` keychain profile
named `irb-notary`) plus every gotcha we've hit lives in
[docs/BUILD_RELEASE.md](docs/BUILD_RELEASE.md) — Part A (first-time), Part B
(arm64), Part C (Intel).

> **Forgot the app's admin password?** It's a local account created at
> first-run setup (not the demo `melissa` credential). Reset it with:
> `"/Applications/IRB Explorer.app/Contents/MacOS/IRB Explorer" --reset-admin`
> then relaunch — first-run setup reappears.

## Layout

```
src/                  Python source (flat layout — no nested package dir)
  app.py              FastAPI factory (mounts JSON API + frontend dist when SERVE_FRONTEND=True)
  config.py           Pydantic Settings
  pipeline.py         Background-task orchestration + stage applicability rules
  db/                 SQLAlchemy models + session (Study [+ closed_at], Submission, Document,
                      LLMCall, AuditEvent, SubmissionStage, JurisdictionalCheck,
                      TriageClassification, ReviewCheck, Finding, User, AppSetting,
                      InstitutionBrand, BrandKitVersion, BrandAsset)
  ingest/             Upload + storage helpers
  parsing/            Docling parser + Schedule of Assessments detector
  deidentify/         Presidio + LLM verification with API-error fallback
  corpus/             Section-keyed loader + check-to-section validator
  llm/                Multi-provider LLM gateway (audit-logged) + versioned prompts
    client.py         call() + call_vision() entry points
    parsing.py        Shared strict-JSON LLM response parsing (extracted from runners)
    providers/        anthropic_p.py + openai_p.py + base Protocol
    prompts/
      phi_verification.py                  v1 (shipped)
      jurisdictional_is_research.py        v1 (Gate A — SME-approved B1)
      jurisdictional_human_subjects.py     v1 (Gate B — SME-approved B1)
      jurisdictional_institution_engaged.py v2 (Gate C — SME-approved B1)
      triage_classifier.py                 v1 (Stage 3 — C4/C2/C3 policy)
      check_shared.py                      shared review-check scaffolding
      check_*.py (×10)                     8 §46.111 checks + exempt_eligibility
                                           + expedited_eligibility (v1 from D1 guidance)
      brand_extract.py                     v1 (used by branding pipeline)
  audit/              Append-only event log
  auth/               OIDC sign-in, session lifecycle, oidc.py
  api/                JSON API routes (R2: studies + submissions; v0.3.x: auth, admin, health;
                      R3–R5: jurisdictional, triage, review)
    admin/            Admin panel endpoints — auth/storage/llm/retention/signal settings
    auth.py           OIDC sign-in / callback / sign-out
    health.py         /api/healthz
    studies.py        Study CRUD + document upload + close
    submissions.py    Submission CRUD
    stages.py         Stage applicability rows
    jurisdictional.py Stage 2 run / state / per-gate decision (R3)
    triage.py         Stage 3 run / state / decision (R4)
    review.py         Stage 4 run / state + finding disposition (R5)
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
  letters/            6 SME-approved templates (B2/E1); generator is R6 (not built)
    templates/        not_research, nhsr, not_engaged, approved, contingent,
                      deferred_disapproved (SME-approved)
  jurisdictional/     Stage 2 runner + decisions + schemas (R3, BUILT)
  triage/             Stage 3 classifier + decisions + document_requirements (R4, BUILT)
  review/             Stage 4 runner + decisions + routing + schemas + constants (R5, BUILT)
                      type-based routing: exempt → exempt_eligibility; expedited_* →
                      expedited_eligibility; convened_* → 8 §46.111 checks; ALL → required_docs
  determination/      Stage 5 — outcome workflow + PI revision loop (R6, empty)
  postapproval/       Stage 6 — CR / amendment / RNI handlers (R7, empty)
  submission_text.py  Shared submission-text assembly (extracted from runners)
  telemetry/          Content-free signal subsystem (v0.5): catalog loader, signal.*
                      emitters, consent-gated export, per-instance ID (named telemetry,
                      not signal, to avoid shadowing the stdlib module)
  retention/          Scheduled sweeper + tombstones for documents and llm_calls
                      (re-anchored on study closure per G4)
  settings/           Fernet-encrypted runtime config store
  web/                Static-files mount + brand_routes.py
    brand_routes.py   /api/brand/active + /api/admin/brand/* endpoints

frontend/             React + Vite + TypeScript + Tailwind + shadcn/ui
  src/pages/          DashboardPage, NewStudyPage, StudyPage, AdminPage,
                      admin/BrandSetupPage
  src/components/     StageStepper, DocumentsPanel, ThemeProvider,
                      JurisdictionalPanel (R3), TriagePanel (R4),
                      ReviewPanel + review-shared (R5)
  src/components/ui/  shadcn/ui primitives — Button, Card, Input, Label,
                      Select, Tabs (owned in repo)
  src/api/            generated types.gen.ts + typed fetch client + admin.ts
  src/hooks/          useStudies, useAdmin, useBrand, useBrandExtract
  src/lib/            applyKit (CSS variable injection) + contrast (client-side)

corpus/               Pinned regulatory corpus (committed text)
  cfr_45_46/          49 section files, frontmatter-keyed
  cfr_45_46/_meta.yaml  eCFR snapshot pin date (currently 2026-05-07)
  ohrp_guidance/      3 SME-approved docs (engagement of institutions, informed-consent
                      FAQ, vulnerable-populations FAQ) — A2-resolved
  check_to_section.yaml  hand-authored review-check → CFR section map
  document_requirements.yaml  7-review-type × 12-document-kind matrix (v0.3)
  suggestion_catalog.yaml  SME-owned signal suggestion-ID + reason-code taxonomy (v0.5)
  REFRESH_LOG.md      most recent refresh report
  VERSION             corpus semver

scripts/
  fetch_fixtures.py        re-downloads fixture PDFs (idempotent, checksum-verified)
  refresh_corpus.py        pulls 45 CFR 46 via eCFR MCP
  verify_corpus_current.py drift check against latest eCFR snapshot
  verify_brand_current.py  re-extracts active brand kit's source_url and diffs
  verify_mcp.py            smoke test of the eCFR MCP server

alembic/              DB migrations (0001 init → 0014 review_checks_and_findings;
                      0012 jurisdictional_checks, 0013 triage_and_study_closure,
                      0014 review_checks_and_findings)

tests/                Pytest suite + fixtures (613 tests; PDF binaries gitignored)
  api/                JSON API shape tests + admin/
  auth/               OIDC + session lifecycle
  branding/           Pydantic models, scraper, palette, contrast, pipeline,
                      brand routes (incl. AA refusal), rollback
  corpus/             loader + check-mapping validator
  deidentify/         Presidio + LLM verification (stubbed Anthropic)
  ingest/             upload + storage
  jurisdictional/     Stage 2 runner + decisions + short-circuit (R3)
  triage/             Stage 3 classifier + decisions (R4)
  review/             Stage 4 runner + routing + finding dispositions (R5)
  telemetry/          signal catalog + content-free invariant + export (v0.5)
  letters/            Letter template + jurisdictional prompt structure guards
  llm/                multi-provider tests
  parsing/            Docling parser baseline
  retention/          sweeper + tombstones (study-closure anchoring)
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
Stage 2 Jurisdictional Determinations         (R3 — built)
  Gate A: Is it research?      → No: short-circuit (letter draft is R6)
  Gate B: Human subjects?      → No: short-circuit (letter draft is R6)
  Gate C: Institution engaged? → No: short-circuit (letter draft is R6)
  (all three gates always run; analyst accepts / overrides / needs-clarification)
                │
                ▼
Stage 3 Triage & Classification (HITL)         (R4 — built)
  7 review types: Exempt / Expedited (Other|Drug|Device) / Convened (Other|Drug|Device)
  Single classification; analyst accepts or modifies; confirmed triage immutable
                │
                ▼
Stage 4 Review                                 (R5 — built)
  Deterministic required-docs check vs corpus/document_requirements.yaml (advisory — D4)
  Type-routed checks: exempt → exempt_eligibility; expedited_* → expedited_eligibility;
  convened_* → the 8 § 46.111 checks
  Findings workspace with analyst dispositions (accept/modify/reject/needs_clarification)
                │
                ▼
Stage 5 Determination (HITL)                   (R6 — next)
  Approved | Contingent (→ PI revision loop) | Deferred | Disapproved
  Letter drafted; analyst confirms before issuance
                │
                ▼
Stage 6 Post-Approval Oversight                (R7 — planned)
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

### Admin panel — 6 tabs

`/admin` (admin-role only) exposes runtime configuration through a
Fernet-encrypted settings store:

1. **Auth** — OIDC issuer, client id, secret (sealed), mode toggle.
2. **Storage** — local vs S3-compatible backend, bucket, credentials.
3. **LLM** — provider + model per call type (de-id, vision,
   jurisdictional, review, etc.).
4. **Retention** — sweep cadence + per-kind retention windows.
5. **Users** — list, role updates.
6. **Signal** — consent recording + content-free export of the
   cross-institutional signal stream (v0.5).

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

### v0.5 signal substrate (`src/telemetry/`)

A content-free cross-institutional signal subsystem. Stage runners emit
`signal.*` events (`signal.suggestion_surfaced`,
`signal.suggestion_dispositioned`, `signal.consent_recorded`) that ride
the existing audit log; each carries only SME-owned suggestion-catalog
IDs (`corpus/suggestion_catalog.yaml`), enum reason codes, integer
counts, and hash references — **never protocol text**, enforced
structurally (Pydantic `extra="forbid"`, no free-text fields) plus
tests, not prompt discipline. Export is **operator-pull and
consent-gated** via the Signal admin tab. The module is named
`telemetry` (not `signal`) to avoid shadowing the stdlib `signal`
module under flat `PYTHONPATH=src`. See design.md §21.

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
| `SETTINGS_ENCRYPTION_KEY` | _(required when settings store is used)_ | Base64 Fernet key for the encrypted settings table. `make dev` does **not** set this — leaving it unset is fine until you need a feature that reads/writes settings, e.g. **redacted** audit export (Admin → Audit), which persists its HMAC salt there and returns 503 without it. Full-mode export needs no key. |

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
| `POST` | `/api/studies/{id}/close` | Close study (anchors retention sweep) |
| **Stage 2 — Jurisdictional** (R3) | | |
| `POST` | `/api/submissions/{id}/jurisdictional` | Run all three gates |
| `GET` | `/api/submissions/{id}/jurisdictional` | Gate states + decisions |
| `POST` | `/api/submissions/{id}/jurisdictional/{gate}/decision` | Accept / override / needs-clarification |
| **Stage 3 — Triage** (R4) | | |
| `POST` | `/api/submissions/{id}/triage` | Run classifier |
| `GET` | `/api/submissions/{id}/triage` | Classification state |
| `POST` | `/api/submissions/{id}/triage/decision` | Accept / modify |
| **Stage 4 — Review** (R5) | | |
| `POST` | `/api/submissions/{id}/review` | Run type-routed checks |
| `GET` | `/api/submissions/{id}/review` | Checks + findings state |
| `POST` | `/api/review/findings/{id}/disposition` | Disposition a finding |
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
| `*` | `/api/admin/signal/*` | Consent recording + content-free signal export (v0.5) |

The submission-detail response embeds the current jurisdictional,
triage, and review state for the submission. R6/R7 will add the Stage 5
determination + Stage 6 post-approval routes.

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
make test                                          # full suite (~70s; 613 tests)
PYTHONPATH=src .venv/bin/pytest tests/api          # JSON API + auth + admin shape
PYTHONPATH=src .venv/bin/pytest tests/branding     # extractor + AA + confirm flow
PYTHONPATH=src .venv/bin/pytest tests/corpus       # corpus only (~0.2s)
PYTHONPATH=src .venv/bin/pytest tests/deidentify   # de-id (~25s, stubbed Anthropic)
PYTHONPATH=src .venv/bin/pytest tests/jurisdictional # Stage 2 runner + short-circuit (R3)
PYTHONPATH=src .venv/bin/pytest tests/triage       # Stage 3 classifier + decisions (R4)
PYTHONPATH=src .venv/bin/pytest tests/review       # Stage 4 runner + dispositions (R5)
PYTHONPATH=src .venv/bin/pytest tests/telemetry    # signal catalog + content-free invariant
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
[SME_ROADMAP.md](SME_ROADMAP.md). Resolved since the last revision:
the 3 jurisdictional gate prompts (B1), all 6 letter templates (B2 +
E1), the OHRP guidance scope (A2), the per-check "where to look"
guidance (D1), the partner application form (arrived 2026-05-25), and
the retention-anchoring policy (G4 — retain 3 years after study
closure). The rate-limiting unblocker now:

1. **Stipulation conventions (E2)** — blocks R6 (Stage 5 determination
   + letter generator). The 6 letter templates are SME-approved, but
   the determination/letter generator and `determinations` / `letters`
   tables are R6 work that needs E2.

Other open items (do not block the current branch):

- **B3** — override reason-code taxonomy (R5 findings store no
  free-text `analyst_notes`; the content-free posture is deliberate).
- **D1 Q4** — review-check false-positives, as prompt-iteration input.
- **D3** — FDA citations in checks.
- **D4** — advisory required-docs gap behavior (new; needs SME
  sign-off — a missing-doc outcome surfaces but does not block Stage 4
  completion).
- **G7** — signal consent clause wording.
- **Expedited-categories corpus ingestion** — the expedited-category
  list is not yet ingested as committed corpus.
- **G4 sub-questions 2–5** — per-kind retention windows,
  tombstone-after-determination, PHI tier, sweep cadence (shipped with
  documented defaults).

Earlier governance asks remain validated, not blocking: multi-provider
BAA acceptance and the branding vision-LLM-on-public-website pattern.
