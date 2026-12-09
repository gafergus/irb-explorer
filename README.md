# VIA

Deterministic 6-stage pre-review pipeline for IRB submissions: parse,
de-identify, run jurisdictional gates, classify the review pathway, walk
the regulatory criteria, capture the determination outcome, and oversee
the study post-approval.

The system is **advisory, not determinative.** Every finding traces back
to specific document text and a specific regulatory section. Letters are
**drafts** until the analyst confirms. The analyst owns every transition.

See [design.md](design.md) for the full design, the cited regulatory
write-up, and the governance topics the subject-matter reviewers validated.
See [DEMO.md](DEMO.md) for the demo + video-recording guide.
See [docs/postgres.md](docs/postgres.md) for the dual-backend test setup.

The subject-matter review cycle closed on **2026-08-15** with a final answer
packet; the three documents that ran it (review packet, roadmap, open-question
list) were removed with it. What the answers changed is recorded where each
change lives — see the summary at the top of [CLAUDE.md](CLAUDE.md).

## Status

**Stages 1–5 are built.** Phases R1, R2, R3 (Stage 2 jurisdictional
gates), R4 (Stage 3 triage + retention re-anchor), R5 (Stage 4 review
runner), **R6 (Stage 5 determination + PI letters + the Contingent
revision loop)**, most of R8 (auth + admin + retention + deploy infra),
the **adaptive institution branding** cross-cut, and the **v0.5 signal
substrate** have all shipped. Also shipped: a **standalone signed/notarized
macOS desktop app** (double-click, embedded SQLite, first-run key setup),
on-demand **ML packs** (admin Components tab), and an **in-app docs viewer**
(`/docs`). **R7 (Stage 6 post-approval) is the only unbuilt stage.**

Since then the work has been cross-cutting rather than stage-shaped: a
**house voice** for generated prose, **element-level feedback with
steer-and-rerun** and local dictation, an **institution knowledge base**
retrieved into the review prompts, a **learning loop** that turns
corrections into SME-approved few-shot examples, a **head-to-head eval
harness** measuring this product against raw Claude and raw ChatGPT, a
**dual-backend (SQLite + Postgres) test suite**, and a **console
redesign**. Each is described below.

The branding feature adds a setup wizard at `/admin/brand` that extracts
colors, typography, and logo from the institution's website via a hybrid
scraper + Claude vision pass, WCAG-AA-enforced, then themes the entire
UI from the confirmed kit.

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
| **Audit trail** (cross-cut) | Hash-chained `audit_events` + admin browse / verify / export with a chain-head witness | ✅ shipped |
| **House voice** (Wave 0–1) | Register layer in the prompts + advisory vocabulary lint + letter-template CI gate | ✅ shipped |
| **Element feedback** (Wave 2) | Per-element checkboxes + free text, steer-and-rerun, local Whisper dictation | ✅ shipped |
| **Institution KB** (Wave 3) | De-identified SOPs / past determinations retrieved into Stage 4–5 prompts | ✅ shipped |
| **Postgres** | Dual-backend test suite + CI; four latent bugs fixed | ✅ shipped |
| **Learning loop** (Wave 4) | Feedback → PHI-gated candidate queue → published few-shot example sets | ✅ shipped |
| **Head-to-head evals** (Wave 5) | Measured comparison vs raw Claude / raw ChatGPT, replay-by-default | ✅ shipped |
| **Console redesign** (Wave F) | Token layer, dark mode, splash + sign-in, citation margin rule, type scale | ✅ shipped |

**2633 Python tests** and **177 frontend tests**. One test skips
by design: the head-to-head eval has no recorded competitor responses,
and nothing in this repo fabricates what another vendor's model said —
run `--mode=record` with real API keys to produce them. The suite runs
against **both SQLite and Postgres** (`make test-both`). `45 CFR 46` corpus
pinned to the **eCFR 2026-05-07 snapshot** (49 sections across Subparts
A–E, refreshed via the eCFR MCP, corpus version 0.5.0) plus 3
SME-approved OHRP guidance docs. 13 v0.1 review checks + 3 jurisdictional
gates = **16 checks** mapped to **25 citations**, all verified to
resolve.

### What shipped most recently

Six pieces of work, built in dependency order. The first four are one
argument: **the model's context is now inspectable and correctable, and
every correction is provenance rather than a silent overwrite.**

- **House voice** (`src/style/`, `src/llm/prompts/house_style.py`) — a
  versioned register block injected into the generative prompts so
  findings read like an IRB analyst wrote them, plus an **advisory**
  lint that flags banned vocabulary (*no risk*, *high risk*, *Adverse
  Event*) and LLM tells. The lint **flags and never rewrites** — regex
  over regulatory prose will false-positive, and a rewrite the analyst
  didn't ask for is worse than a flag they can dismiss. It runs
  **blocking in CI** over `src/letters/templates/*.md`, so an SME edit
  that introduces "high risk" is caught at PR time.
- **Element feedback + steer-and-rerun** (`src/feedback/`) — checkboxes
  and free text on any AI-produced element; where a `(prompt_id,
  llm_call_id)` triple exists, the analyst can **re-run the check with
  their correction appended** to the user prompt. The original is
  snapshotted into `element_revisions` before the live row is updated,
  capped at 3 rounds, and refused on a terminally-dispositioned
  finding. Dictation runs through a **local** Whisper pack; **audio is
  never persisted** — transcribe, then `unlink` in a `finally`, with a
  structural test forbidding a storage import in that module.
- **Institution knowledge base** (`src/kb/`) — the institution's own
  SOPs and past determinations, ingested through the **full
  de-identification pipeline** (no "SOPs aren't PHI" carve-out),
  chunked per section, embedded locally, and retrieved into Stage 4/5
  prompts. `corpus/` stays keyed and deterministic; the KB is retrieved
  and probabilistic, and they never mix — retrieval is **refused in
  code** for Stage 2 jurisdictional gates, because "is this research
  under §46.102(l)?" is a federal-definition question and local
  precedent has no business answering it.
- **The learning loop** (`src/learning/`) — feedback becomes a
  **candidate**, an admin approves it, and approved candidates publish
  into a frozen few-shot `example_set` injected into that check. The
  gate that matters: **promotion runs the candidate through Presidio +
  LLM verification and blocks on `needs_human_review`.** This is the
  only place analyst free text crosses from one submission's local
  record into every future prompt for that check.
- **Head-to-head evals** (`evals/head_to_head/`) — the "how does it
  compare to Claude/ChatGPT" question, measured. Baselines run
  **through the same LLM gateway**, so they get audit rows too and the
  comparison is honest. Replay-by-default from checksummed fixtures, so
  CI costs nothing and asserts only *our* thresholds — letting a
  competitor's model version break your build is a self-inflicted
  outage. The metric a smarter competitor still cannot pass is
  **auditability**: five mechanically-checkable properties, chief among
  them "every `evidence_excerpt` is a verbatim substring of the
  submission."
- **Console redesign** (Wave F) — a token layer with real dark mode,
  self-hosted fonts (the desktop app is offline), a splash page and
  sign-in screen, and the **citation margin rule**: every AI-produced
  element renders with its citation, outcome, and provenance in a left
  gutter behind a hairline, the way an annotated statute is set. Status
  colors are **deliberately excluded from brand injection** — a
  `fail_major` must look like a `fail_major` at every institution.

## Quick Start

```bash
make install                     # creates .venv, installs deps + spaCy model
make fixtures                    # downloads + verifies fixture PDFs
make refresh-corpus              # pulls 45 CFR 46 from eCFR MCP (one-time)
make db-upgrade                  # applies alembic migrations 0001 → 0023
make dev                         # FastAPI on http://127.0.0.1:8000

# In a second terminal:
cd frontend && npm install
npm run dev                      # Vite + React on http://127.0.0.1:5173
```

The React app on `:5173` proxies `/api/*` to FastAPI on `:8000`. Use
`:5173` as the user-facing URL during development. `/` is the splash
page; the console lives at `/studies`.

Want something to look at? Seed a fully-worked study — synthetic
protocol → gates → triage → findings → Contingent letter → revision →
final approval:

```bash
PYTHONPATH=src .venv/bin/python scripts/seed_demo.py          # add to the dev DB
PYTHONPATH=src .venv/bin/python scripts/seed_demo.py --reset  # wipe seeded rows first
```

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
make test                                     # backend on SQLite (2633 tests)
make test-pg-docker                           # same suite on Postgres (starts a container)
make test-both                                # both backends, sequentially
cd frontend && npm run typecheck              # frontend types
cd frontend && npm run test                   # vitest (177 tests)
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

Render any repo markdown document to a PDF **with its images intact**
(pandoc drops them — see the script's docstring for why):

```bash
PYTHONPATH=src .venv/bin/python scripts/render_md_pdf.py design.md
# → wrote design.pdf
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

## Postgres

SQLite is the shipping artifact — it's what the desktop app embeds — but
a server deployment runs Postgres, and the two disagree about what the
schema means. The suite now runs against **both**:

```bash
make pg-up            # start a postgres:17-alpine container on :55432
make test-pg          # run the suite against it
make pg-down          # tear it down
make test-pg-docker   # up + test + down in one shot
make test-both        # SQLite, then Postgres
```

`tests/conftest.py` switches backends on `TEST_DATABASE_URL`; the
Postgres path truncates and restores the audit chain head between tests
rather than recreating the database, so a full run costs seconds rather
than minutes. CI runs both.

Doing this was not ceremony. It found **four real bugs**, all the same
shape — a constraint the schema declares that one backend enforces and
the other quietly ignores:

- **SQLite never enforced foreign keys at all** (it needs `PRAGMA
  foreign_keys=ON` per connection, which was missing), so every FK in
  the schema was decorative under the backend we test on most.
- `review_checks.outcome` was `String(16)` holding a 19-character value
  — silently truncated by SQLite, rejected by Postgres (migration
  0022).
- The audit-export cursor accepted an 18-digit sequence number that
  overflows Postgres `INT4`.
- The jurisdictional runner dereferenced a submission it had not
  confirmed existed.

`OPEN-PG` in `src/audit/chain.py` is **now closed for the code path it
named**: `lock_head()`'s `SELECT … FOR UPDATE` branch and the
concurrency test that earns it (20 concurrent writers, no forked chain)
both execute against real Postgres. Full notes in
[docs/postgres.md](docs/postgres.md).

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

- `VIA (Apple Silicon).dmg`
- `VIA (Intel).dmg`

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
APP_PATH="dist/VIA.app" bash scripts/sign_app.sh        # → Authority=Developer ID Application…, flags=0x10000(runtime)
APP_PATH="dist/VIA.app" bash scripts/notarize_app.sh    # → status: Accepted; "The staple and validate action worked!"
```

**One-time setup** (paid Apple Developer account, Developer ID cert set to
*Always Allow* in the login keychain, and a `notarytool` keychain profile
named `irb-notary`) plus every gotcha we've hit lives in
[docs/BUILD_RELEASE.md](docs/BUILD_RELEASE.md) — Part A (first-time), Part B
(arm64), Part C (Intel).

> **Forgot the app's admin password?** It's a local account created at
> first-run setup (not the demo `demo` credential). Reset it with:
> `"/Applications/VIA.app/Contents/MacOS/VIA" --reset-admin`
> then relaunch — first-run setup reappears.

## Layout

```
src/                  Python source (flat layout — no nested package dir)
  app.py              FastAPI factory (mounts JSON API + frontend dist when SERVE_FRONTEND=True)
  config.py           Pydantic Settings
  pipeline.py         Background-task orchestration + stage applicability rules
  db/                 SQLAlchemy models + session (Study [+ closed_at], Submission, Document,
                      LLMCall, AuditEvent, AuditChainHead, SubmissionStage,
                      JurisdictionalCheck, TriageClassification, ReviewCheck, Finding,
                      Determination, Stipulation, DeterminationLetter, Revision,
                      ElementFeedback, ElementRevision, KBDocument, KBChunk,
                      ExampleCandidate, ExampleSet, ExampleSetMember, User, AppSetting,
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
      check_shared.py                      shared review-check scaffolding + the five
                                           optional prompt slots (house style, examples,
                                           KB context, prior output, steer)
      check_*.py (×10)                     8 §46.111 checks + exempt_eligibility
                                           + expedited_eligibility (from D1 guidance)
      house_style.py                       versioned register block (Wave 1)
      brand_extract.py                     v1 (used by branding pipeline)
  audit/              Hash-chained append-only event log
    log.py            record_event — the ONLY sanctioned writer (structural test)
    chain.py          lock_head + row hashing; the SQLite and Postgres paths
    query.py          shared query builder backing both browse and export
    redact.py         payload key classification (safe / PII) + structural guard
    export.py         CSV / JSONL / PDF, full or redacted, chain-head witnessed
  auth/               OIDC sign-in, session lifecycle, oidc.py; local single-user mode
  style/              House voice (Wave 0–1)
    vocabulary.py     25 rules: banned terms, register preferences, LLM tells
    lint.py           lint_prose / lint_markdown — flags, never rewrites
    api.py            per-field lint surfacing for the API layer
  feedback/           Element feedback + steer-and-rerun (Wave 2)
    registry.py       ElementType → (ORM class, id attr); test asserts totality
    service.py        record_feedback + rerun_with_steer (round-capped)
    transcribe.py     local Whisper via ML pack; audio never persisted
  kb/                 Institution knowledge base (Wave 3)
    chunking.py       one chunk per parsed section, split/merge at boundaries
    embed.py          Embedder protocol + local ONNX pack backend
    index.py          brute-force numpy cosine, invalidated on any KB write
    retrieve.py       top-k retrieval; Stage 2 refused in code
    ingest.py         parse + full de-identification before anything is stored
  learning/           The learning loop (Wave 4)
    candidates.py     feedback → candidate queue
    promotion.py      the PHI gate — blocks on needs_human_review
    sets.py           frozen rendered example blocks, versioned + hashed
  api/                JSON API routes
    admin/            Admin endpoints — settings, users, retention, signal, mlpacks,
                      environment, audit, kb, learning
    auth.py           OIDC sign-in / callback / sign-out
    desktop.py        First-run setup for the packaged app
    docs.py           Whitelisted markdown docs for the in-app /docs viewer
    health.py         /api/healthz + /api/app-info (corpus pin, version)
    studies.py        Study CRUD + document upload + close
    submissions.py    Submission CRUD
    stages.py         Stage applicability rows
    jurisdictional.py Stage 2 run / state / per-gate decision (R3)
    triage.py         Stage 3 run / state / decision (R4)
    review.py         Stage 4 run / state + finding disposition (R5)
    determination.py  Stage 5 outcome / stipulations / letter / revision / finalize (R6)
    feedback.py       Element feedback, steer-rerun, revision history, transcription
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
  federal_register_mcp/  Federal Register change-watch client (non-runtime)
  desktop/            PyInstaller entry point: uvicorn thread + WKWebView window
  mlpacks/            On-demand heavy ML components (SHA-256 verify, safe extract,
                      sys.path activation) — parsing, ASR, embeddings
  letters/            Generator + 6 SME-approved templates (B2/E1)
    generator.py      Jinja render with corpus-resolved citations; draft-then-confirm
    stipulation_conventions.py  E2 placeholder (tone/specificity/deadline)
    templates/        not_research, nhsr, not_engaged, approved, contingent,
                      deferred_disapproved (SME-approved prose)
  jurisdictional/     Stage 2 runner + decisions + schemas (R3, BUILT)
  triage/             Stage 3 classifier + decisions + document_requirements (R4, BUILT)
  review/             Stage 4 runner + decisions + routing + schemas + constants (R5, BUILT)
                      type-based routing: exempt → exempt_eligibility; expedited_* →
                      expedited_eligibility; convened_* → 8 §46.111 checks; ALL → required_docs
  determination/      Stage 5 — outcome workflow + PI revision loop (R6, BUILT)
                      deterministic suggested outcome from confirmed Stage-4 findings;
                      stipulation adequacy gates the one contingent → approved transition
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
  src/index.css       THE token layer — palette, dark mode, self-hosted fonts,
                      type scale, motion. Must stay HSL-triple-compatible with
                      src/branding/css.py or brand injection breaks.
  src/pages/          LandingPage (splash), SignInPage, DashboardPage, NewStudyPage,
                      StudyPage, DocsPage, AdminPage, admin/{BrandSetupPage,
                      KnowledgeBaseTab, LearningTab, RevertPanel}
  src/components/     AppShell + PageHeader (the one frame), CitedBlock (the citation
                      margin rule), Ornament (generated SVG imagery — the app is
                      offline), TypeScale, StageStepper, DocumentsPanel, ThemeProvider,
                      JurisdictionalPanel, TriagePanel, ReviewPanel + review-shared,
                      DeterminationPanel, ElementFeedback, LintFlags,
                      ContextDisclosure, BrandBand, BrandLogo, audit/
  src/components/ui/  shadcn/ui primitives — Button, Card, Input, Label, Select,
                      Tabs, Badge, Skeleton, Separator, Alert, EmptyState (owned in repo)
  src/api/            generated types.gen.ts + typed fetch client + admin.ts
  src/hooks/          useStudies, useAdmin, useBrand, useBrandExtract, useFeedback
  src/lib/            applyKit (CSS variable injection) + contrast (client-side)

corpus/               Pinned regulatory corpus (committed text)
  cfr_45_46/          49 section files, frontmatter-keyed
  cfr_45_46/_meta.yaml  eCFR snapshot pin date (currently 2026-05-07)
  ohrp_guidance/      3 SME-approved docs (engagement of institutions, informed-consent
                      FAQ, vulnerable-populations FAQ) — A2-resolved
  check_to_section.yaml  hand-authored review-check → CFR section map
  document_requirements.yaml  7-review-type × 12-document-kind matrix (v0.3)
  suggestion_catalog.yaml  SME-owned signal suggestion-ID + reason-code taxonomy (v0.5)
  ml_packs.yaml       optional ML-pack catalog (id/version/url/sha256) — parsing,
                      ASR (Whisper), embeddings
  REFRESH_LOG.md      most recent refresh report
  VERSION             corpus semver

evals/                Offline evaluation suites, each cases.yaml + evaluator + run
  letters/            golden-file letter rendering (no LLM — pure Jinja vs golden md)
  document_requirements/  deterministic required-docs matrix
  head_to_head/       irb_explorer vs raw Claude vs raw ChatGPT; replay by default,
                      --mode=record for the real run; RECORDED.md pins model IDs
  jurisdictional/ triage/ findings/   scaffolded, blocked on SME ask C1

scripts/
  fetch_fixtures.py        re-downloads fixture PDFs (idempotent, checksum-verified)
  refresh_corpus.py        pulls 45 CFR 46 via eCFR MCP
  verify_corpus_current.py drift check against latest eCFR snapshot
  verify_brand_current.py  re-extracts active brand kit's source_url and diffs
  verify_mcp.py            smoke test of the eCFR MCP server
  seed_demo.py             a fully-worked demo study, intake → final approval
  render_md_pdf.py         markdown → PDF with images actually embedded
  build_ml_pack.py         package an ML pack + emit its checksum
  build_release_dmgs.sh    both arches: build → sign → notarize → staple → .dmg

alembic/              DB migrations (0001 init → 0023_example_sets). Recent:
                      0018_audit_chain, 0019_llm_call_context, 0020_element_feedback,
                      0021_institution_kb, 0022_widen_review_outcome, 0023_example_sets

tests/                Pytest suite + fixtures (2633 tests; PDF binaries gitignored)
  api/                JSON API shape tests + admin/
  audit/              hash chain, redaction classification, export, concurrency
  auth/               OIDC + session lifecycle
  branding/           Pydantic models, scraper, palette, contrast, pipeline,
                      brand routes (incl. AA refusal), rollback, token contract
  corpus/             loader + check-mapping validator
  deidentify/         Presidio + LLM verification (stubbed Anthropic)
  determination/      Stage 5 outcome, stipulations, letters, revision loop (R6)
  evals/              drives the evals/ suites as pytest cases
  feedback/           steer-and-rerun, round cap, revisions, transcription (Wave 2)
  ingest/             upload + storage
  jurisdictional/     Stage 2 runner + decisions + short-circuit (R3)
  kb/                 chunking, embedding, retrieval, stage refusal (Wave 3)
  learning/           candidate queue + the PHI gate + example sets (Wave 4)
  style/              vocabulary rules, lint, letter-template conformance (Wave 0)
  triage/             Stage 3 classifier + decisions (R4)
  review/             Stage 4 runner + routing + finding dispositions (R5)
  telemetry/          signal catalog + content-free invariant + export (v0.5)
  letters/            Letter template + jurisdictional prompt structure guards
  llm/                multi-provider tests + prompt-slot invariants
  parsing/            Docling parser baseline
  retention/          sweeper + tombstones (study-closure anchoring)
  settings/           encrypted store round-trip

.github/workflows/tests.yml         full suite on SQLite AND Postgres 17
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
  Gate A: Is it research?      → No: short-circuit
  Gate B: Human subjects?      → No: short-circuit
  Gate C: Institution engaged? → No: short-circuit
  (all three gates always run; analyst accepts / overrides / needs-clarification)
  KB retrieval is REFUSED here — a federal-definition question, not a local one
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
  Prompt context: REGULATIONS (authoritative) → institutional KB → calibration
  examples → house style → the submission
  Findings workspace with analyst dispositions (accept/modify/reject/needs_clarification),
  per-element feedback, and steer-and-rerun (max 3 rounds, revisions preserved)
                │
                ▼
Stage 5 Determination (HITL)                   (R6 — built)
  Approved | Contingent (→ PI revision loop) | Deferred | Disapproved
  Suggested outcome is deterministic from confirmed Stage-4 findings
  Letter drafted with corpus-resolved citations; analyst confirms before issuance
  Contingent → resubmit → stipulation adequacy → the one sanctioned finalize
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

Since migration 0019 each `llm_calls` row also carries **what shaped that
specific call**: `kb_chunks_referenced`, `steer_hash`, `steer_round`,
`example_set_version`, `example_set_hash`, `house_style_version`. The
full text was always in the input blob; these columns exist so a
reviewer can correlate without reading blobs, and so purging a blob
under retention doesn't destroy the linkage. `GET
/api/admin/llm-calls/{id}/context` resolves the pinned sections and the
KB chunks back to their text — without it the columns would be a promise
rather than a capability.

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
`subject_id` (OIDC `sub`), `email`, `display_name`, and `institution`.
It no longer carries a role that decides anything: `users.role` survives
only as a legacy column read by bootstrap, and live authorization is
`src/auth/roles.py`.

**A role is held in a module, not in the system.** Three tiers:

| Tier | Table | Scope |
|---|---|---|
| Module role | `user_module_roles` | `admin` or `analyst` in **one** module (`irb_review`, `consent`); one row per person per module, so re-granting is how a role changes |
| System admin | `system_admins` | the whole install, waterfalling through every module gate. Granted, never derived: `irb_review:admin` + `consent:admin` is still not a system admin |
| Vendor super-admin | `super_admin_grants` | a separate axis, not a higher rung: time-limited (`expires_at` is NOT NULL), install setup and diagnostics, never subject data; checked per request, so revocation lands on the next call |

Access is gated at the **router**, not the route, by five factories in
`src/auth/dependency.py`: `require_module_member(M)`,
`require_module_admin(M)`, `require_any_module_admin()`,
`require_system_admin()`, `require_super_admin()`. Install-wide surfaces
(settings, retention, components, environment, vendor grants,
`system-admins`, the brand wizard) take the system tier; IRB Review's own
content (knowledge base, learning loop, removed documents, the queue)
takes `require_module_admin(irb_review)`; the Users screen and the audit
trail take any module admin and filter per caller once inside.

**Lockout guards.** `grant_module_role` / `revoke_module_role` are the
only writers of `user_module_roles`, and they refuse (409) any change that
would leave a module with no administrator; the system tier has the same
guard for the install. The guard lives in the role functions rather than
the API because federated login also calls them with whatever the IdP's
groups map to, so a directory edit is a second way to demote someone. A
refused change is audited (`auth.module_role_lockout_refused`), and the
`idp` path logs and carries on rather than failing the sign-in.

### Admin panel — 11 tabs

`/admin` exposes runtime configuration through a Fernet-encrypted
settings store. Tabs are gated per the tiers above: install-wide tabs
need the system tier, IRB Review content tabs need `irb_review:admin`,
and Users and Audit open to any module admin:

1. **Authentication** — OIDC issuer, client id, secret (sealed), mode toggle.
2. **Storage** — local vs S3-compatible backend, bucket, credentials.
3. **LLM Provider** — provider + model per call type (de-id, vision,
   jurisdictional, review, etc.).
4. **Environment** — runtime environment configuration.
5. **Retention** — sweep cadence + per-kind retention windows.
6. **Users** — list, per-module grants and revokes, system-admin grants.
7. **Signal** — consent recording + content-free export of the
   cross-institutional signal stream (v0.5).
8. **Components** — install optional ML packs from a catalog URL or a
   local file (parsing, ASR, embeddings), SHA-256 verified.
9. **Knowledge Base** — upload institution SOPs and past determinations,
   watch parse + de-identification, reindex, and **preview exactly what
   would be injected** via the search endpoint.
10. **Calibration** — the learning-loop review queue: approve or reject
    example candidates and publish frozen example sets per check.
11. **Audit** — browse, aggregate, verify, and export the hash-chained
    audit trail (CSV / JSONL / PDF, full or redacted).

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

### Audit trail (`src/audit/`)

Every `audit_events` row goes through `record_event` — the only
sanctioned writer, enforced by a structural test that forbids
constructing an `AuditEvent` anywhere else in `src/`. Rows are **hash
chained**: each carries `seq`, `prev_hash`, and `row_hash`, written under
a serialized lock on a singleton `audit_chain_head`. The Admin → Audit
tab browses, aggregates, verifies, and exports the trail; every export
embeds the chain head and logs its own egress as `audit.exported`.

Be precise about what this buys: **chaining detects modification and
deletion, it does not prevent tampering.** Anyone with database write
access can rewrite rows and recompute hashes, and the chain will verify
clean. The chain head embedded in every export is what makes an export
evidence — an auditor holding an older export can show that a later head
no longer matches.

### House voice + vocabulary lint (`src/style/`)

Two layers, deliberately separate. The **prompt layer**
(`src/llm/prompts/house_style.py`) is a versioned register block telling
the model to write like an IRB analyst; it's recorded on
`llm_calls.house_style_version` and an institution can *add* to it
without deleting the base. The **lint layer** (`src/style/`) is 25
regex rules — banned terms, register preferences, LLM tells — computed
**on read**, never stored, so an analyst's edit re-lints instantly.

It flags and never rewrites. That's not timidity: regex over regulatory
prose will false-positive, and an unrequested rewrite of a finding
someone is about to sign is worse than a flag they can dismiss. In CI
the same rules run **blocking** over the letter templates.

### Element feedback + steer-and-rerun (`src/feedback/`)

Reason-code checkboxes plus free text on any AI-produced element. Where
the element came from a real LLM call, the analyst can **re-run it with
their correction appended** — same prompt module, a `STEER` block in the
*user* message, and an explicit instruction that the correction is not
evidence and must not flip the outcome merely because the analyst
disagrees.

The guardrails exist because this feature runs *against* hard constraint
#3 in the inverse direction. "No automated determination" polices the
machine deciding; unbounded steer-rerun opens the mirror failure — an
analyst arguing until the model agrees, leaving an audit record that
shows an "AI-proposed finding" the analyst actually authored. So:
rounds are capped at 3, the original is snapshotted into
`element_revisions` before the live row is touched, `steer_round` is
queryable, and any revision `> 0` is labelled **"revised after analyst
steer"** wherever it appears. Steer is refused outright on a terminally
dispositioned finding. **This changes what a finding's provenance means
and was ratified by the SMEs on 2026-08-15** (ask 4.1).

Dictation runs a **local** Whisper pack — no cloud ASR, and explicitly
not the Web Speech API, whose WKWebView implementation ships audio to
Apple. **Audio is never persisted**: transcribe from a temp file, then
`unlink` in a `finally`. The audit event asserts `audio_persisted:
false` and a structural test forbids importing storage in that module.
The microphone entitlement and usage description are asserted in
`tests/test_pyinstaller_spec.py`, because without both the feature works
in `make dev` and fails silently in the signed app.

### Institution knowledge base (`src/kb/`)

The institution's own SOPs, past determinations, and board conventions,
retrieved into Stage 4 and Stage 5 prompts so the model calibrates to
how *this* office works.

> `corpus/` is **keyed and deterministic**. `institution_kb` is
> **retrieved and probabilistic**. Different tables, different loaders,
> different prompt blocks, different UI treatment. They never mix.

Three decisions worth stating:

- **Everything goes through the full de-identification pipeline.** No
  "SOPs aren't PHI" carve-out. Past determinations are unambiguously
  identity-bearing, SOPs only *usually* aren't, and one misclassified
  upload puts identifiers into every future prompt permanently and
  silently.
- **Retrieval is refused in code for Stage 2.** Injecting local
  precedent into "is this research under §46.102(l)?" is exactly how an
  institution's habit becomes a regulatory conclusion.
- **KB chunks never render in the citation component.** Different
  border, a persistent "institutional practice — not regulation" tag,
  and collapsed by default. An analyst who mistakes precedent for
  regulation once will do it again, and then the letter goes out.

Embedding is brute-force numpy cosine over the chunk table — the correct
algorithm at this N, not a compromise. With no embedding pack installed,
documents still ingest and chunks still store; retrieval returns nothing
and the prompt gets **no KB block at all**, never a degraded one.

> **Known gap: the embedding pack is macOS-only.** `corpus/ml_packs.yaml`
> publishes `darwin-arm64` and `darwin-x86_64` and no Linux entry, so on
> the Docker deployment the knowledge base ingests and chunks but can
> never become searchable. That's the designed no-pack behaviour rather
> than a failure, but the server deployment is the multi-user one and so
> the install that most wants a KB. Nothing blocks the fix —
> `onnxruntime` and `tokenizers` both ship manylinux wheels — it just
> needs a pack built and checksummed. Marked `OPEN` in
> `src/kb/embed.py`. Found when CI first ran on Linux.

### The learning loop (`src/learning/`)

`element_feedback` → `example_candidates` (an admin-reviewed queue) →
`example_sets` (frozen few-shot blocks injected into that check).
Candidate creation is **explicit and defaults off** — auto-drafting from
every piece of feedback creates a queue nobody reads, and a queue nobody
reads is where a PHI-bearing steer eventually gets promoted.

**The PHI gate is the load-bearing safety property.** Candidate prose is
analyst free text that will be injected into *every future prompt for
that check*. Promotion runs it through Presidio plus LLM verification,
stores only the redacted text, and **blocks on `needs_human_review`**.
This is the one place analyst free text crosses from one submission's
local record into everything that follows.

`rendered_block` is frozen at publish, for the same reason the audit
chain froze its hashing: if the renderer changes, an old
`example_set_hash` no longer corresponds to reproducible text and the
audit claim quietly breaks.

Gated on `require_module_admin(irb_review)`. The separate `reviewer`
role was retired on 2026-09-03 (existing reviewers mapped upward to
`irb_review:admin`), so the institution's module admin now controls what
the model is taught. If that ownership belongs back with the SMEs, it
returns as a decision to revisit; `tests/auth/test_reviewer_role_retired.py`
records the choice.

### Head-to-head evaluation (`evals/head_to_head/`)

The "how does it compare to Claude or ChatGPT" question, answered with
measurements. Three systems — this product, raw Claude, raw ChatGPT —
over SME-authored ground truth on synthetic submissions.

Baselines run **through the same LLM gateway**. Carving an exception
into "every LLM call goes through this module" is how that rule erodes,
and routing them through it means the baselines get audit rows too, so
the auditability comparison is measured rather than asserted.

Eight metrics, of which two carry the argument:

- **Hallucinated-citation rate.** Structurally 0 here; baselines emit
  sections that don't exist.
- **Auditability**, expressed as five mechanically-checkable properties
  rather than a vibe — chief among them that every `evidence_excerpt` is
  a **verbatim substring of the submission**. Baselines pass the two
  properties the gateway grants them and structurally fail the rest.
  **This is the metric a competitor cannot pass by getting smarter.**

Precision and recall are reported **separately**, never blended: a
baseline that fires on everything scores high recall and terrible
precision, and that gap is the product argument. Deliberately **not**
LLM-as-judge for correctness — an Opus judging Opus on regulatory
interpretation launders the same model's errors into the score.

Replay-by-default from `input_hash`-keyed fixtures, so CI costs nothing
and any prompt change auto-invalidates the fixture. CI asserts **our**
thresholds only; letting a competitor's model version break your build
is a self-inflicted outage.

## Configuration

Set via environment variables, a `.env` file at the repo root, or the
admin panel (encrypted settings table).

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATABASE_URL` | `sqlite:///./irb_explorer.db` | SQLAlchemy URL. Postgres is supported and CI-tested — see the Postgres section. |
| `TEST_DATABASE_URL` | _(unset → SQLite)_ | Points the test suite at Postgres instead. Set by `make test-pg`. |
| `STORAGE_DIR` | `./data` | Originals, parsed JSON, de-identified JSON, LLM blobs, brand assets. |
| `ANTHROPIC_API_KEY` | _(required for LLM verification)_ | Anthropic API key (or AWS/GCP creds for Bedrock/Vertex). |
| `OPENAI_API_KEY` | _(required if any `openai_*` provider is selected)_ | OpenAI / Azure OpenAI key. |
| `PHI_LLM_VERIFICATION_ENABLED` | `True` | Set to `False` to ship Presidio-only. |
| `PHI_VERIFICATION_MODEL` | `claude-sonnet-4-6` | Default model for the de-id verification pass. |
| `BRAND_ADMIN_ENABLED` | `False` | Temporary gate on the `/admin/brand` wizard; the wizard itself requires the system-admin tier (OPEN-B1). |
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
| **Stage 5 — Determination** (R6) | | |
| `POST` | `/api/submissions/{id}/determination/run` | Suggest outcome from confirmed findings |
| `GET` | `/api/submissions/{id}/determination` | Determination + stipulations + letter state |
| `POST` | `/api/submissions/{id}/determination/decision` | Analyst chooses the outcome |
| `POST` | `/api/submissions/{id}/determination/stipulations` | Author / update stipulations |
| `POST` | `/api/submissions/{id}/determination/letter` | Draft the letter |
| `POST` | `/api/submissions/{id}/determination/letter/confirm` | Confirm — the only path to issuance |
| `POST` | `/api/submissions/{id}/determination/revision` | Record a PI revision |
| `POST` | `/api/submissions/{id}/determination/finalize` | Contingent → approved (all stipulations adequate) |
| **Element feedback** (Wave 2) | | |
| `POST` | `/api/submissions/{id}/feedback` | Record checkboxes + optional free text |
| `POST` | `/api/submissions/{id}/feedback/{fid}/rerun` | Re-run the element with the steer applied |
| `GET` | `/api/submissions/{id}/elements/{type}/{eid}/history` | Revision history for comparison |
| `POST` | `/api/submissions/{id}/feedback/transcribe` | Local Whisper; audio never persisted |
| `GET` | `/api/feedback/capabilities` | Whether dictation is available, and why not |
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
| `PATCH` | `/api/admin/users/{id}/role` | Refuses (501): `users.role` no longer grants anything |
| `PUT / DELETE` | `/api/admin/users/{id}/modules/{module}` | Grant / revoke a module role; 409 if it would leave the module without an admin |
| `GET / PUT / DELETE` | `/api/admin/system-admins[/{id}]` | The install tier; 409 on removing the last one |
| `POST / GET` | `/api/admin/vendor/grant`, `/vendor/grants`, `/vendor/revoke/{grant_id}` | Time-limited vendor super-admin grants |
| `POST` | `/api/admin/retention/sweep` | Run retention sweep on demand |
| `*` | `/api/admin/signal/*` | Consent recording + content-free signal export (v0.5) |
| `GET` | `/api/admin/llm-calls/{id}/context` | Resolve pinned sections + KB chunks back to text |
| **Admin — Knowledge Base** (Wave 3) | | |
| `POST / GET` | `/api/admin/kb/documents` | Upload (parse + de-identify) / list |
| `GET / DELETE` | `/api/admin/kb/documents/{id}` | Detail / remove |
| `POST` | `/api/admin/kb/documents/{id}/supersede` | Point an old document at its replacement |
| `POST` | `/api/admin/kb/reindex` | Backfill embeddings (e.g. after a pack install) |
| `GET` | `/api/admin/kb/capability` | Embedding backend availability |
| `GET` | `/api/admin/kb/search?q=…` | Preview exactly what would be injected |
| **Admin — Calibration** (Wave 4) | | |
| `GET / POST` | `/api/admin/learning/candidates` | Review queue / propose a candidate |
| `POST` | `/api/admin/learning/candidates/{id}/{approve,reject}` | Disposition (approve runs the PHI gate) |
| `GET / POST` | `/api/admin/learning/sets` | List / publish a frozen example set |
| `GET` | `/api/admin/learning/sets/{check_id}/preview` | The exact block that would be injected |
| **Admin — Audit** | | |
| `GET` | `/api/admin/audit/{events,summary,facets}` | Browse, aggregate, filter |
| `GET` | `/api/admin/audit/verify` | Re-walk and verify the hash chain |
| `GET` | `/api/admin/audit/export` | CSV / JSONL / PDF, full or redacted |
| `GET` | `/api/admin/audit/export-capability` | Pre-flight: which export modes are available |
| **Misc** | | |
| `GET` | `/api/app-info` | Version + corpus pin (drives the corpus badge) |
| `GET` | `/api/docs/{slug}` | Whitelisted markdown for the in-app docs viewer |

The submission-detail response embeds the current jurisdictional,
triage, review, and determination state for the submission. R7 will add
the Stage 6 post-approval routes.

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
- **Stage applicability is tracked, not implicit** — a short-circuited
  stage must be recorded `not_applicable`.
- **No protocol content in the signal stream** — catalog IDs, enum
  codes, integer counts, and hashes only; enforced by schema plus a
  structural type walker, not prompt discipline.
- **The eCFR MCP is refresh-only — never in the runtime hot path.**

Added by the recent work:

- **No analyst free text reaches a future prompt un-de-identified** —
  example-candidate promotion runs Presidio + LLM verification and
  blocks on `needs_human_review`.
- **No KB content can reach a citation slot** — `Finding.citation_
  section_id` resolves against the corpus loader, the response schema
  has no KB field, and a test asserts the absence of any path.
- **Dictated audio is never persisted** — asserted positively in the
  audit event and structurally by forbidding a storage import.
- **Steer cannot silently rewrite provenance** — round-capped, original
  revision preserved, and labelled wherever the element appears.

## Testing

```bash
make test                                          # full suite (2633 tests)
make test-both                                     # SQLite, then Postgres
PYTHONPATH=src .venv/bin/pytest tests/api          # JSON API + auth + admin shape
PYTHONPATH=src .venv/bin/pytest tests/audit        # hash chain + redaction + export
PYTHONPATH=src .venv/bin/pytest tests/branding     # extractor + AA + confirm flow
PYTHONPATH=src .venv/bin/pytest tests/corpus       # corpus only (~0.2s)
PYTHONPATH=src .venv/bin/pytest tests/deidentify   # de-id (~25s, stubbed Anthropic)
PYTHONPATH=src .venv/bin/pytest tests/jurisdictional # Stage 2 runner + short-circuit (R3)
PYTHONPATH=src .venv/bin/pytest tests/triage       # Stage 3 classifier + decisions (R4)
PYTHONPATH=src .venv/bin/pytest tests/review       # Stage 4 runner + dispositions (R5)
PYTHONPATH=src .venv/bin/pytest tests/determination # Stage 5 + revision loop (R6)
PYTHONPATH=src .venv/bin/pytest tests/style        # vocabulary + lint + template conformance
PYTHONPATH=src .venv/bin/pytest tests/feedback     # steer-rerun + round cap + transcription
PYTHONPATH=src .venv/bin/pytest tests/kb           # chunking + retrieval + stage refusal
PYTHONPATH=src .venv/bin/pytest tests/learning     # candidate queue + the PHI gate
PYTHONPATH=src .venv/bin/pytest tests/evals        # the offline eval suites
PYTHONPATH=src .venv/bin/pytest tests/telemetry    # signal catalog + content-free invariant
PYTHONPATH=src .venv/bin/pytest tests/letters      # template + prompt structure (~1s)
PYTHONPATH=src .venv/bin/pytest tests/parsing      # Docling parse (~20s warm, ~90s cold)
PYTHONPATH=src .venv/bin/pytest tests/retention    # sweeper + tombstones
PYTHONPATH=src .venv/bin/pytest tests/settings     # encrypted store round-trip
cd frontend && npm run typecheck                   # frontend types
cd frontend && npm run test                        # vitest (177 tests)
```

Test isolation: on SQLite every test gets a fresh database file and
storage dir via the autouse `isolated_database` fixture in
`tests/conftest.py`; on Postgres the same fixture truncates between
tests and restores the audit chain head, so a full run stays in
seconds. The dev DB at `./irb_explorer.db` is never touched by the
suite — but it also isn't auto-migrated, so run `make db-upgrade` after
pulling new code.

## Open dependencies

The subject-matter review cycle **closed on 2026-08-15** with a final answer
packet. Everything it settled is built; see the summary at the top of
[CLAUDE.md](CLAUDE.md), and [design.md §10](design.md) for the architectural
framing.

Three things the packet did not settle, kept visible because they are real
gaps rather than pending questions:

- **Register exemplars.** The house-style block was never read by an analyst,
  and the requested prose exemplars never arrived. The four verbatim
  stipulations in `letters/stipulation_conventions.SME_EXEMPLARS` are the only
  real IRB prose this product has, and they are pinned as the register
  baseline in `evals/letters/golden/contingent_sme_exemplars.md`. Read that
  file to see what "sounds like an IRB analyst" currently means here.
- **Dictation accuracy.** No recording was supplied, so the speech-model size
  was chosen without measurement. `feedback/transcribe.IRB_VOCABULARY` biases
  decoding toward the risk-determination vocabulary the SME named as most
  damaging to get wrong, which mitigates but does not measure.
- **One real de-identified submission per review type.** Still the critical
  path for three of the four eval suites, and not something an SME answer
  could have provided.

Routed elsewhere, and not engineering blockers:

- **Privacy** — which vendor account the branding vision call and the
  de-identification verification call run under, and under what agreement.
- **IT** — macOS microphone policy (central pre-approval vs. a one-time
  prompt) and how the ~60 MB speech pack reaches locked-down machines. Both
  install paths are built.
- **Counsel** — the signal-export consent clause. Engineering has drafted one
  in `src/telemetry/consent_clause.py`; it is marked as requiring review, the
  admin screen says so to the operator, and the field set it describes is
  pinned by a test so it cannot silently drift.

Also outstanding, engineering-side: the OHRP expedited-categories list and the
limited-IRB-review FAQ are not yet in the pinned corpus. Both are registered
in `scripts/fetch_ohrp_guidance.py`; hhs.gov returns 403 to some networks, so
they need an operator run of `make refresh-ohrp-guidance` from a machine that
can reach it.
