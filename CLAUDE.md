# CLAUDE.md

Orientation for Claude Code working in this repo. The full design lives in
[design.md](design.md). This file is the operational quick-ref.

## The SME review cycle is closed

The subject-matter reviewers returned their final answer packet on
**2026-08-15** and confirmed no further input is coming. The three tracking
documents that existed to run that cycle — the review packet, the phase
roadmap, and the consolidated open-question list — were removed with it. A
list of open questions and a plan for getting them answered no longer describe
anything.

What the answers changed is recorded where each change lives: in the prompt
modules, `src/review/routing.py`, `corpus/check_to_section.yaml`,
`src/letters/stipulation_conventions.py`, `src/learning/policy.py` and
design.md. Every one of those carries the ask number and, where it matters,
the SME's words verbatim — so a decision that looks arbitrary can be traced to
who made it.

**Do not re-create an open-asks document.** If a new question arises, it is an
engineering decision to make and document, not an ask to file.

### What the final packet changed, in one place

- **§ 46.111 on every submission** (ask 1.1). The reported defect: "the tool
  did not evaluate the test protocol for ANY of the .111 criteria." Every
  review type now walks all eight criteria; `limited_irb_review` was split out
  as its own check, routed for `exempt` only.
- **Draft stipulations** (asks 1.1 + 2.1). Nothing generated them. Four
  verbatim SME exemplars now define the conventions, and
  `determination/stipulation_drafting.py` proposes one draft per kept finding.
- **Per-criterion false positives** (ask 2.2). All eight answered; encoded as
  `DO_NOT_FLAG` in each check prompt.
- **FDA in scope** (ask 2.3). 21 CFR 50/56/312/812 pinned under `corpus/cfr_21/`,
  riding *alongside* 45 CFR 46 for drug and device review types.
- **Device boundary** (ask 1.2). "Approved device used in accordance with its
  labeling"; the discriminator is whether it is evaluated for safety/efficacy.
- **Learning loop declined** (ask 4.2), hard-gated in `learning/policy.py` —
  **REVERSED by the SME through the product owner 2026-09-14** ("this
  should affect the BEHAVIOR of the system. They need an easy way to see
  what was done and how it will be integrated"). The gate is now
  `LearningSettings.enabled`, off by default; see "The learning loop is on,
  admin-curated" below.
- **KB opened at every stage** (ask 6.1); past determinations refused (ask 6.2).
- **Reviewer role** (ask 4.3) — **REVERSED by the product owner
  2026-09-03; the role is retired and an institution admin now controls
  what the model is taught. See the Auth section.**
- **Steer cap 5 / 0 = unlimited** (ask 4.1),
  **dictation off by default** (ask 5.2), **contrast override** (ask 8.2).

## Status snapshot (R6 determination + revision loop; desktop app; ML packs; audit admin screen)

**Newest work** (everything below is on `main` unless a bullet names a
branch):

- **Five stages; the PI's response reviewed inside Stage 5 (branch
  `feat/wp3-five-stages`, SME round two item 3, 2026-09-14)** — "once a
  determination letter is issued, the analyst should have the option to
  close the study, OR to push through a response from a PI." Migration 0039
  retires Stage 6 (rows kept, `not_applicable`), adds `revisions.kind`,
  `documents.revision_id`, `review_checks.revision_id`,
  `findings.revision_id`, and on `stipulations` the source link
  (`source_check_id` / `source_finding_id`) and the proposal columns.
  `src/review/revision_runner.py` re-runs only the checks behind the open
  stipulations, cache bypassed, into a second set keyed by revision, and
  proposes adequacy the analyst confirms through the existing route. Two
  endpoints, two events (`review.revision_reviewed`,
  `review.adequacy_proposed`). See "After the letter" below.

- **Admin-curated learning (branch `feat/wp1-learning-loop`, SME round two
  item 1, 2026-09-14)** — the loop declined on 2026-08-15 is on, behind two
  human gates. `LearningSettings.enabled` (system admin, Setup → Analyst
  feedback, default off) decides whether corrections are *collected*: a
  `modify` disposition or an applied steer becomes a pending
  `example_candidate` through `src/learning/intake.py`, the one writer,
  which runs the PHI gate on the way in and records a refusal as a
  `rejected` row with the text withheld. An IRB module admin decides what is
  *taught*, per candidate, on Content → Calibration, which shows what the
  model said, what the analyst changed it to, and — as the server-rendered
  prompt slot — what approving does (`GET .../candidates/{id}/effect`).
  Publishing stays a second step, counted on the screen and done per check
  by `POST .../sets/{check_id}/publish-approved`, which keeps what is live
  and adds the new. No migration. The admin route count moves 78 → 83.

- **Institutional policy that conflicts with the regulation (branch
  `feat/kb-policy-conflicts`, SME round two item 2, 2026-09-14)** — "if
  policies/KB conflict with the regs, VIA will call out the inconsistencies."
  Migration 0038 adds `kb_policy_conflicts` and the check's own status on
  `kb_documents`; `src/kb/conflicts.py` runs as the last ingest step, one
  gateway call per chunk against the three pinned sections it most
  resembles; a flagged chunk is still retrieved with a `NOTICE:` line inside
  the KB fence; the KB tab gains a Conflicts panel with Confirm / Dismiss.
  See "An empty knowledge base says why it is empty" below for the rules.
  The admin route count moves 75 → 78.

- **Assignment and the queue (branch `feat/wp4-submission-assignment-queue`,
  SME round two item 4, 2026-09-14)** — "the audit page is useless right
  now." The trail says what happened; the queue says what is waiting and on
  whom. Migration 0037 adds `submissions.assigned_at` and
  `studies.protocol_number`; the assignee columns themselves
  (`analyst_id` / `analyst_user_id_fk` / `analyst_user_name`) already existed
  from 0031 and nothing wrote them — `src/review/assignment.py` is now their
  **only** writer (pinned structurally, like `grant_module_role`), refuses a
  non-member of IRB Review and a closed study, and writes `review.assigned` /
  `review.reassigned` / `review.unassigned`. `src/review/queue.py` assembles
  one row per open submission from facts already recorded (assignee snapshot,
  `derive_current_stage`, `entered_at` falling back to the previous stage's
  `completed_at`, `run_progress.any_running`); `GET /api/admin/queue` is the
  module admin's view, `GET /api/queue/mine` and `/unassigned` any member's,
  and `PUT`/`DELETE /api/submissions/{id}/assignee` is one route with two
  doors — an admin assigns anyone, an analyst self-claims what nobody holds.
  Frontend: Admin lands on the Queue; Audit stays under Records and is also a
  panel on the study record pinned to that submission; the studies page shows
  "My queue" with Claim; `protocol_number` is editable on the study header.

- **Identity and module roles (branch `feat/identity-and-module-roles`)** —
  migration 0028 replaces the global `users.role` with `user_module_roles`
  (one role per person per module) and adds time-limited
  `super_admin_grants`; access is gated once per router rather than once per
  route (20 per-route gates deleted; 3 router declarations now cover 84
  admin routes — counting method pinned in design.md §16.4 and enforced by
  `tests/auth/test_route_count.py`, because this figure has been wrong four
  times); identity arrives through an `AuthProvider` seam with a real
  in-process mock OIDC IdP behind `MOCK_IDP_ENABLED`. The `reviewer` role is
  retired, reversing SME ask 4.3 Q2 — see the Auth section below for the
  consequence, which is that an institution admin now controls what the
  model is taught.

- **The module system (branch `feat/identity-and-module-roles`)** —
  migration 0032 adds `module_entitlements`, and **absence of a row means
  OFF**. A module runs when its code is present AND it is entitled;
  `src/app.py` mounts `registry.active()`, the conjunction of the two, so a
  module nobody bought serves no routes and answers 404 rather than 403.
  First run switches IRB Review on through the activation layer, wired at all
  four call sites that mint the first administrator. Module-owned migrations
  run under their own `version_table` (`alembic_version_consent`), never as a
  branch of the core chain. `src/modules/pack.py` is the single install
  gateway. Consent is the second module and a deliberate shell — it exists so
  install → migrate → enable → disable actually runs against something. See
  "Modules" below and `docs/MODULE_PACKS.md`.

- **Final SME answer packet applied (2026-08-15)** — the largest single
  content change since R5, and the reason the SME tracking documents are
  gone. Summarised under "The SME review cycle is closed" above; the two
  structural pieces are `src/review/routing.py` (every review type now walks
  the eight § 46.111 checks) and `corpus/cfr_21/` (21 CFR 50/56/312/812
  pinned, injected alongside 45 CFR 46 for drug and device types).

- **Audit trail admin screen + hash chaining** — `audit_events` gains
  `seq`/`prev_hash`/`row_hash` + a singleton `audit_chain_head`
  (migration 0018); `record_event` chains under a serialized head lock
  (SQLite now runs WAL + busy_timeout). New `src/audit/{chain,query,
  redact,export}.py` and `src/api/admin/audit.py`: browse, aggregate,
  verify, and export (CSV/JSONL/PDF, full or redacted). One shared
  query builder backs both browse and export, so what you see is what
  you download. Every export embeds the chain head as a witness and
  writes an `audit.exported` event. Because the export controls are
  navigation links (a non-200 is not catchable in JS), both failure
  modes are pre-flighted by `GET /audit/export-capability` (missing
  `SETTINGS_ENCRYPTION_KEY` → redacted disabled; `pdf_max_events` →
  PDF disabled over the cap), and the desktop app sets
  `webview.settings['ALLOW_DOWNLOADS']` — without it WKWebView silently
  cancels the download while the trail still claims the egress.
- **R6 Stage 5 — Determination + letters** — `determinations` /
  `stipulations` / `determination_letters` tables (migration 0015);
  deterministic suggested outcome from confirmed Stage-4 findings
  (`src/determination/workflow.py`), Jinja letter generator with
  corpus-resolved citations + draft-then-confirm (`src/letters/generator.py`;
  stipulation conventions in `stipulation_conventions.py`, defined 2026-08-15
  from the SME's four verbatim exemplars), determination API +
  `DeterminationPanel`.
- **R6 Contingent revision loop** — `revisions` table + stipulation adequacy
  (migration 0016); record-revision / mark-adequacy / finalize-after-revision
  (the one sanctioned `contingent → approved` transition, gated on all
  stipulations adequate) + revision UI. Full flow validated end-to-end:
  bad protocol → findings → Contingent PI letter → resubmit → adequacy →
  final Approval.
- **Standalone desktop app** — PyInstaller macOS `.app` (`src/desktop/main.py`):
  uvicorn-in-thread + WKWebView window + auto-migrate + per-user data dir,
  local single-user mode, first-run Anthropic-key/offline setup
  (`src/api/desktop.py`), back/forward nav. `resource_root()` for frozen-bundle
  paths; signed + notarized `.dmg` pipeline (`VIA.spec`,
  `entitlements.plist`). numpy k-means replaced sklearn in the branding palette.
- **ML packs** — `src/mlpacks/` + `corpus/ml_packs.yaml`: optional heavy ML
  components install on demand outside the bundle (SHA-256 verify, safe
  extract, sys.path activation). Admin **Components** tab installs from a
  catalog URL or a local file.
- **In-app docs viewer** — `src/api/docs.py` serves a whitelist of markdown
  docs; the frontend `/docs` page renders them.

Earlier (v0.3.x bundle + v0.5 signal substrate + R3 + R4 + R5, all on `main`):

- **v0.3 baseline** (PR #1) — Study layer, multi-doc intake, 7-type triage
  scaffolding, RNI terminology.
- **Adaptive institution branding** (PR #2) — `/admin/brand` setup wizard,
  hybrid scrape + Claude vision extraction, WCAG-AA enforcement,
  versioned + rollback brand kits.
- **a11y + audit-log test fix** (PR #3) — `aria-label` + `title` on the
  Kind `<select>`; `test_audit_log_records_full_deid_path` updated to
  create a Study before inserting a Submission (NOT NULL `study_id`).
- **v0.3.x bundle** (PR #4) — OIDC auth + Users table, admin panel
  (5 tabs), Fernet-encrypted settings store, retention sweeper with
  tombstones, multi-provider LLM gateway, Dockerfile + GHA build-image
  workflow.
- **CI fixes** (PR #5, #6) — free runner disk + CPU-only PyTorch so the
  multi-arch container image builds without dragging in CUDA.
- **v0.5 signal substrate** (PR #11) — cross-cutting `src/telemetry/`
  subsystem: SME-owned suggestion catalog, `signal.*` events riding the
  audit log, content-free invariant enforced structurally,
  consent-gated operator-pull export, Signal admin tab. Migrations
  chain unchanged (no new table).
- **R3 jurisdictional gates** (merged to `main`) — Stage 2 built
  end-to-end: `jurisdictional_checks` table (migration 0012),
  `src/jurisdictional/` runner (all three gates always run;
  corpus-injected regulation text incl. `OHRP_GUIDANCE_engagement`) +
  analyst decisions (accept/override/needs_clarification,
  short-circuit on confirmed "no"), run/state/decision API,
  JurisdictionalPanel frontend, `corpus/ohrp_guidance/` populated with
  the 3 A2-approved docs, gate prompts A/B at v1 (B1-approved) + C at v2.
- **R4 triage + retention re-anchor** (this branch,
  `feat/r4-triage-retention`) — Stage 3 built end-to-end:
  `triage_classifications` table + `studies.closed_at` (migration
  0013), `triage_classifier` prompt v1 (C4/C2/C3 policy encoded),
  `src/triage/` runner (single classification, corpus-injected
  §46.104/§46.110/subpart text, strict-retry, no row on double parse
  failure) + analyst decisions (accept/modify only; confirmed triage
  immutable), run/state/decision API + SubmissionDetail embed,
  TriagePanel frontend, document-requirements gap evaluation lifted
  into product code (`evaluate_requirements`). Retention sweeper
  re-anchored on study closure per G4 (SME-resolved 2026-06-08):
  open-study records never purge; `POST /api/studies/{id}/close`.
  Shared modules extracted: `src/submission_text.py`,
  `src/llm/parsing.py`.
- **R5 Stage 4 review-check runner** (this branch,
  `feat/r5-review-runner`) — Stage 4 built end-to-end: `review_checks`
  + `findings` tables (migration 0014), 10 check prompt modules (8
  §46.111 + `exempt_eligibility` + `expedited_eligibility`) built from
  the D1 "where to look" guidance (SME 2026-06-08),
  `src/review/` runner with type-based routing (exempt →
  `exempt_eligibility` only; expedited_* → `expedited_eligibility` only,
  NOT the 8 .111 checks; convened_* → the 8 §46.111 checks; ALL →
  deterministic `required_docs`), strict-retry + per-check failure
  isolation (no row + `review.check_failed` + continue + raise at end),
  finding dispositions (accept/modify/reject/needs_clarification;
  `needs_pi_clarification` re-dispositionable, terminal dispositions
  immutable), completion-requires-all-expected-checks (a partial/failed
  run does NOT complete — surfaces `checks_missing`), advisory
  `required_docs` (a missing-doc outcome surfaces but does NOT block
  completion — see SME ask D4), run/state/disposition API +
  SubmissionDetail embed, ReviewPanel frontend, `review_provider` /
  `review_model` LLMSettings (Opus-class default).

**Tests passing** — 2569 Python tests collected, 2567 passing and 2 skipped
(`tests/evals/test_head_to_head_eval.py` skips until someone records real
competitor-model responses; nothing in this repo fabricates them — and
`tests/parsing/test_docling_parser.py` skips on a clone that has not run
`make fixtures`). Frontend: 176 vitest tests across 25 files, plus
`tsc -b --noEmit`. Both figures are what `PYTHONPATH=src pytest -q` and
`npx vitest run` printed on 2026-09-15 on `main` after WP-1 and WP-3 merged;
either branch's own figure was stale the moment the other landed.
The **core** migration chain is `0001 → 0007 → 0009 (branding) →
0008_llm_call_provider → 0009_app_settings → 0010_users → 0011_retention_tombstones
→ 0012_jurisdictional_checks → 0013_triage_and_study_closure
→ 0014_review_checks_and_findings → 0015_determinations_and_letters → 0016_revision_loop
→ 0017_local_auth → 0018_audit_chain → … → 0023_example_sets → 0024_study_archive
→ 0025_finding_clarification → 0026_document_removal
→ 0027_clarification_letters → 0028_identity_and_module_roles
→ 0029_system_admin → 0030_audit_event_scope → 0031_attribution_snapshots
→ 0032_module_entitlements → 0033_llm_call_cache → 0034_kb_retrieval_outcome
→ 0035_max_tokens_escalated → 0036_entitle_existing_installs
→ 0037_assignment_and_protocol_number → 0038_kb_policy_conflicts
→ 0039_five_stages`.
(An earlier draft of this file said 0030 and 0032 were "claimed by parallel
work in flight" and that attribution chained 0031 off 0029. Both branches
landed here; read the chain off `down_revision` and it is linear, 0028 through
0032, with no fork.)
(The numerically-odd ordering earlier in the chain is intentional —
`0008_llm_call_provider`
chains after `0009_branding` to linearize the heads created when the
branding work and the in-flight v0.3.x work merged out of order; see
the file's `down_revision`).

**A module's chain is not part of that one.** Consent's is `c001` alone,
recorded in `alembic_version_consent` and run by `modules/migrate.py`, never
by `alembic upgrade head`. See "Modules" below; `make db-upgrade` moves core
and nothing else, which is why enabling a module is what applies its schema.

The partner's IRB application form arrived 2026-05-25 (OneAegis xForm
export, PR #9). The SMEs approved the jurisdictional gates, all six
letter templates, the per-check "where to look" guidance and the v0.1
OHRP guidance scope on 2026-06-10, and returned the **final answer
packet on 2026-08-15** — see "The SME review cycle is closed" above.
R3, R4, R5 and R6 are all built, and everything the final packet
changed is in.

**What remains genuinely unanswered**, recorded here so it is not
mistaken for settled and not left as a phantom ask:

- **Register exemplars — ANSWERED 2026-08-18.** The house style block was
  never read ("I have no idea what these items are referring to") and the
  5–10 prose exemplars were "WILL ADD LATER". What arrived is better than
  what was asked for: the *same* review written well and written poorly
  (`evals/register/sme_good.md`, `sme_weak.md` — verbatim, do not edit). A
  minimal pair makes register measurable rather than describable, and the
  four `_SME_PAIR` rules in `src/style/vocabulary.py` are read straight off
  the difference. `evals/register/` asserts they discriminate: silent on the
  good version, firing on the weak one.

  **Open conflict, deliberately unresolved.** The SME's own good example
  violates two rules the same SME gave us — it writes "Full Board review"
  (ask 3.4 Q2 said "convened") and "enrolling participants" (ask 3.4 Q1
  picked "subject"). An answer about preferred terms and the prose someone
  actually writes are different evidence, and the prose is newer. Both stay:
  the rules are warnings, so they advise rather than block, and the conflict
  is pinned in `KNOWN_CONFLICTS` instead of being silently resolved.
  Controlled vocabulary is SME-owned — this needs their call, not
  engineering's.
- **Dictation accuracy — MEASURED 2026-08-18.** A 2m17s recording arrived,
  the SME dictating the good example above, so there is ground truth. Through
  the shipped stack (`small.en`, int8):
  - Every risk determination and every regulatory citation transcribed
    correctly. The SME's stated priority (ask 5.1 Q2) is satisfied and the
    model size is no longer a guess.
  - `IRB_VOCABULARY` changed **4 tokens out of 328** — two punctuation, two a
    device brand name it got wrong with the hint *and* without it. On
    regulatory terms the hint does nothing, because they were already right.
  - The real error class is study-specific proper nouns: "Aerin Medical
    Vivaer Stylus" came out "vivir", which no general IRB word list can fix.
    `feedback/transcribe.study_terms` now seeds the hint from the
    submission's own de-identified text, which turned "vivir" into "Vivaer"
    on the same audio. De-identified is load-bearing: person names are
    already gone, so biasing toward "names in this study" cannot bias toward
    a patient.
- **Routed elsewhere, not to engineering:** the vendor account for the
  branding vision call and the de-identification verification call
  (Privacy), macOS microphone policy and ML-pack distribution (IT), and
  the signal consent clause (counsel — engineering has drafted one in
  `src/telemetry/consent_clause.py`, marked as needing review).

## Long-running stages report progress, and claim their run

Both run endpoints return `{"status": "queued"}` and do the work in a
BackgroundTask. `src/run_progress.py` is what makes that visible, and it
answers two questions from two sources on purpose:

- **Position** ("6 of 11") comes from the database — each check writes its row
  as it finishes, so the count survives a restart and cannot drift from what
  is actually on disk.
- **Liveness** ("a worker is on this right now") is in-process, because that
  is what the fact is. A row count cannot tell a live run from one that died
  halfway. Being in-process means it is lost on restart, which reads as "not
  running" — the truthful answer for work that is no longer happening.

`progress.begin()` is also the fix for the double-POST race both endpoints
used to document: the claim and the check happen under one lock, so a second
click gets a 409 instead of queueing a duplicate set of LLM calls. Every
runner must release in a `finally` — a stuck claim turns a transient provider
failure into a permanent block.

## The request body is capped before a route exists

`app.py` mounts `api/body_limit.py::BodySizeLimitMiddleware` first, ahead of
everything. It counts `http.request` bodies as they arrive and refuses past
`MAX_REQUEST_BODY_BYTES` with a 413, so the application below never asks for
the next chunk.

This is not the same cap as `modules/pack.py::MAX_PACK_BYTES`, and the two
must not be collapsed. `MAX_PACK_BYTES` caps the *pack* and produces the
readable 422; the transport cap is deliberately looser by an envelope's worth,
so an oversized pack is answered by the layer that knows what a pack is. A
route cannot do the transport's job here — `UploadFile` spools the whole body
to disk before a route body runs, so by the time `write_capped` gets control
the bytes have already landed.

If you add an upload endpoint, it inherits this. If you need a tighter limit
for one route, cap it in the route as well; never raise the transport cap to
suit a single endpoint.

## Two ways a model call fails, and they need different fixes

**A cut-off answer is not a badly-written one.** Both arrive as unparseable
text, so until 2026-09-12 nothing told them apart: truncated output took every
caller's malformed-output path and was answered by re-rendering a *stricter*
prompt, which adds no room. Across a three-model comparison, 8 of 9 strict
retries were truncation, and one check failed twice, wrote no row, and left the
review incomplete with the determination gate shut.

`ProviderResult.truncated` is the distinction (`stop_reason == "max_tokens"` on
Anthropic, `finish_reason == "length"` on OpenAI). The gateway retries a
truncated answer once with `_TRUNCATION_ESCALATION`× the budget, capped at
`_ESCALATION_CEILING`, **before the row is written** — which matters, because
`max_tokens` is not part of `input_hash`, so a recorded truncated answer would
share a key with the complete one and be replayed forever.

Escalation is a safety net, not a substitute for a sane budget: it costs a
whole extra call. `tests/llm/test_truncation.py` asserts every output budget in
the product in one place, because raising the review check alone would have
left triage and the gates on 1024 — the same failure, waiting.

**`temperature` is asked for, never assumed.** c422c35 sent `temperature=0`
unconditionally to make decoding greedy. It is **deprecated on the current
model generation** — `claude-opus-5`, `claude-sonnet-5` and `claude-opus-4-8`
all answer 400, and the last of those is this repo's shipped default for both
`review_model` and `triage_model`. So a default install could not run a single
review check, and the notarized DMGs shipped that way.

Nothing caught it: every test stubs the provider, so **no test exercises a real
adapter against a real API**, and every measurement run happened to pin
`claude-sonnet-4-5-20250929`, which still accepts it.

The repair is self-healing rather than a list of model names, because a list is
exactly what rotted — which models accept this parameter is the provider's to
change, and it changed without us. The adapter sends it, and on a 400 that
names `temperature` retries without it and remembers, per model, for the
process. One wasted round trip per model, never per call.

**Consequence worth stating:** on a model that refuses the parameter,
determinism rests on the gateway cache **alone**. A bypassed re-run on such a
model is sampling at the provider's default.

## An empty knowledge base says why it is empty

`kb/retrieve.py::retrieve` returns a `Retrieval` — chunks plus a
`RetrievalOutcome` — not a bare list. Four ways to get no chunks, and they are
not the same fact:

- `disabled` — retrieval is off for this stage, or `top_k` is 0.
- `unavailable` — **the knowledge base could not run.** A misconfiguration
  somebody has to go and fix.
- `no_matches` — it ran and nothing cleared `min_score`. An ordinary result.
- `hits` — chunks came back.

Returning no chunks is still right in the first three cases: partial
institutional context is worse than none, because the model cannot tell which
it received. What changed is that the reason travels with the result, onto
`llm_calls.kb_retrieval_outcome` (migration 0034) and the `llm.call` payload.
NULL there means the call predates the column and is **not** the same as
`disabled`.

**Two different faults both produced a silent empty KB**, and neither
announced itself:

1. The ML pack resolved under the pre-rename data directory, so
   `embedding_capability()` reported it not installed. Fixed in 49061ec — see
   "Where the data lives is resolved, not asserted".
2. The pack present on disk but absent from `sys.path`. `embedding_capability()`
   checks the **filesystem, not importability**, so it answers "Ready." and
   `embed_texts` then raises `EmbeddingUnavailable`. `src/app.py` documents
   this taking out the KB in the Docker image. Any process that does not call
   `activate_installed_packs()` hits it — which will include the **Arq workers
   at R8**, in a separate process, where nobody is watching.

Both now log a warning and record `unavailable`.

**And the warning had to be made receivable first.** `alembic/env.py` called
`fileConfig(...)` with the default `disable_existing_loggers=True`, which sets
`disabled = True` on every logger that already exists — for the life of the
process. `desktop/main.py` runs `command.upgrade(cfg, "head")` in-process at
every launch, after the app's modules are imported, so the shipped desktop
build lost log-based diagnostics from startup onward, on a local single-user
install with nobody watching a log aggregator. `tests/alembic/
test_logging_survives_migration.py` holds that line. A diagnostic nobody can
receive is not a diagnostic.

**The knowledge base is also checked against the regulation, at ingest.**
SME round two, item 2 (2026-09-14): "if policies/KB conflict with the regs,
VIA will call out the inconsistencies — perhaps during onboarding as part of
building the KB." The fence made local practice uncitable as law; nothing
asked whether it *contradicted* the law. `kb/conflicts.py::
check_document_conflicts` is the last step of `ingest_kb_document`: for each
embedded chunk it ranks the 184 pinned sections by cosine against the chunk's
own vector (a `SectionIndex` built once per corpus version), injects the top
`SECTIONS_PER_CHUNK`, and asks `llm/prompts/kb_conflict_check.py`'s narrow
question — does the passage **permit what a cited provision forbids, forbid
what it requires, or misstate a threshold, definition or timeline** it sets.
**Stricter than the regulation is not a conflict**, and the prompt says so in
both halves (`tests/kb/test_conflict_prompt.py` pins the wording, since the
model's judgement is not testable). A proposed `section_id` that does not
resolve through `corpus.loader`, or was not among the sections shown, drops
that conflict — hard constraint 1, the rule findings live under. Rows land in
`kb_policy_conflicts` (migration 0038) with an attribution snapshot on the
disposition and no FK. The same four-way honesty applies as above: no
embedding pack is `unavailable` on the document, never "0 conflicts";
`KBSettings.conflict_check_max_chunks` (default 2000) bounds one document's
spend and past it the status is `capped` with the numbers, never a silent
skip; a passage the model could not answer readably after the strict retry
is `failed`, counted. Token totals are logged and ride
`kb.conflict_checked`. Re-checking is free — nothing bypasses the gateway
cache — and a `confirmed` / `dismissed` row is never re-opened by a re-check.
**A flagged chunk is still retrieved.** The SME asked for the inconsistency
called out, not the policy hidden: `RetrievedChunk.conflict_notices` carries
one line per `open` or `confirmed` conflict and `render_kb_block` writes it
as `NOTICE: This institutional passage was flagged on <date> as conflicting
with 45 CFR § 46.xxx; the regulation governs.` inside the KB fence;
`dismissed` renders nothing. That label is formatted by string shape, not
`citation_label`, because retrieval must never import the corpus loader
(`tests/kb/test_boundary.py`). Confirm / Dismiss-with-reason live on the KB
tab, on the IRB module-admin router; the quotes and rationale stay in the
table and never enter an audit payload.

## Where the data lives is resolved, not asserted

`data_dir.resolve_data_dir()` decides the per-user data directory for all four
callers — `desktop/main.py`, `desktop/config_store.py`, `mlpacks/paths.py` and
`modules/registry.py`. Do not rebuild that path anywhere else.

The 2026-09 rename changed the directory from `IRB Explorer` to `VIA` while
**every comment around the constant said the name had been kept**, precisely
so existing installs would keep their key material and database. The intent
was recorded and the code did the other thing, silently. An upgraded install
came up looking like a new one — no studies, no settings, no Anthropic key,
and no ML packs, which also drops the parser to the native backend without
saying so. It is the likely reason the knowledge base was empty for the whole
2026-09-10 comparison run: the embedding pack was under the old name and
`retrieve()` returned nothing.

Reverting the constant would have been wrong in the other direction — fresh
installs of the renamed build have real data under `VIA`. So the order is:
`IRB_DATA_DIR` wins outright; else the current name if it holds a real
install; else a legacy name if one does; else the current name, because a
machine with nothing on it is a new install.

**"A real install" is the identity files, never the directory.** The machine
this was found on had `VIA/ml-packs/demopack` and nothing else, while the
database, both keys and five packs sat under the old name. `settings.key` and
`irb_explorer.db` are the markers; `ml-packs` and `modules` deliberately are
not, because a bare pack directory is left by a probe rather than a person and
counting it masked the real install.

**Nothing is created and nothing is merged.** Resolving is a read —
`modules.registry.installed_root` depends on that, since a discovery that made
the directory would leave one behind on every machine that installs nothing.
And if both names hold real installs the current one is used and the legacy
one is left untouched: which of two databases is the real one is not a
question this can answer, and the wrong answer destroys somebody's work.

## The same text returns the same answer

A submission reviewed twice says the same thing. This is a product guarantee,
not a tendency, and it is built in `llm/client.py` rather than bought from the
provider.

**Temperature 0 is necessary and nowhere near sufficient.** Both adapters now
send `temperature=0` — the API default is 1.0, the most variable setting
there is, and nobody had ever chosen it. But greedy decoding only removes the
randomness *we* control. Hosted inference is not bit-identical run to run
(floating-point reduction order varies with batch shape) and the Messages API
exposes no seed. Anyone claiming determinism from temperature alone is wrong.

**The guarantee is the gateway's cache.** `call()` already hashed the entire
rendered prompt — system plus every message, which is the submission text, the
pinned regulation text, the KB chunks, the house-style block and any analyst
steer. So `(input_hash, provider, model)` keys a recorded answer, and the key
needs **no invalidation logic**: change the document, the prompt version, the
corpus, the KB or the model and the hash differs by construction. Nothing can
go stale, because nothing is keyed on anything narrower than what was sent.

Three things the cache must never do, each pinned by a test in
`tests/llm/test_determinism.py`:

- **Serve a failed call.** A provider outage is not a result; replaying one
  would freeze a transient failure into a permanent answer for that text.
- **Serve a purged blob.** Retention deletes the transcript and keeps the row.
  The hash still matches and the answer is gone, so the call re-runs — it does
  not fail, and it does not return nothing.
- **Hide that it was a replay.** A `hit` writes its own `llm_calls` row with
  `cache_status`, `cache_source_call_id`, and token columns left **NULL** —
  not zero. "Nothing was spent" and "we did not record it" are different
  claims and an auditor totalling cost has to be able to tell them apart.

**A re-run is a deliberate act, so it bypasses.** Running a stage that already
has a result means a person asked again: all three stage runners detect it
(`_already_classified`, `_gate_already_ran`, `_check_already_ran`) and pass
`bypass_cache=True`. A re-run button that returns the recorded answer is not a
re-run, it is a refresh that lies about what it did. The guards that refuse
re-runs which must not happen *at all* — a completed review, a dispositioned
finding — are separate and still apply.

A bypass writes `llm.cache_bypassed` carrying both output hashes and
`answer_changed`, **whether or not the answer moved**. "We re-asked and got
the same thing" is the more reassuring result and an event written only on
disagreement would make agreement invisible. The fresh answer then becomes the
recorded one, so determinism resumes from it — otherwise the next ordinary
call would silently undo the override.

**Two identical calls in flight at once get one answer.** Found on the built
bundle 2026-09-16: two identical documents uploaded in the same second both
missed the lookup — neither was recorded yet — and the model answered the
same `input_hash` two different ways at temperature 0 (one contained "Wait,
let me reconsider"). Both landed under one key; a later study replayed
whichever wrote last. `call()` now holds a per-hash lock from lookup through
record (`_IN_FLIGHT`), so the second caller waits and replays: one provider
call, identical answers. In-process, which is the whole story while stages are
BackgroundTasks in one uvicorn; at R8 this becomes a database claim, the way
`run_progress.begin()` is.

**Nothing that is merely an accident of how a submission was assembled may be
in the prompt.** The hash is only as good as what goes into it, and twice now
something with no bearing on the review has been in there. First the FILENAME,
in every document header, so a rename re-asked the model (fixed 2026-09-13).
Then the ORDER — `submission_text.py` concatenated documents by `created_at`,
so the same protocol and consent form attached the other way round produced a
different prompt, a different `input_hash` and a second set of model calls;
found 2026-09-22 by diffing the prompts of two submissions built from the same
files (identical length, identical token count, four reordered blocks, and the
verdicts agreed — which is exactly why it had to be fixed rather than
tolerated: the answers were the same and the product could not tell they would
be). `_reading_order` now sorts on revision cycle, then document kind in the
`DocumentKind` enum's own order, then **the de-identified text itself**.
Deliberately not the id (a per-install uuid), the filename (not de-identified,
and kept out of the prompt for that reason) or `created_at` (upload order
again) — the tie-break has to be a fact about the documents, so that two
installs holding the same consent form and assent assemble the same prompt.
`tests/test_submission_text_identity.py` is where both live.

A steered re-run needs none of this: the steer is in the prompt, so the hash
differs already. Same for the `strict=True` retry each runner makes on a
malformed response — a different rendering is a different key, which is why
the retry can succeed at all.

## The learning loop is on, admin-curated

SME ask 4.2 (2026-08-15) declined calibration examples — "To start off, I
think having the system behave identically for everyone is best" — and
`learning/policy.py` hard-gated the loop off in source, below the settings
layer, so no operator could flip it alone. On 2026-09-14 the SME reversed
that through the product owner: "this should affect the BEHAVIOR of the
system. They need an easy way to see what was done and how it will be
integrated." Both decisions are recorded verbatim at the gate, and
`tests/learning/test_gate_reversed.py` is where the reversal lives — the same
shape as `test_reviewer_role_retired.py`, so a deleted `test_disabled.py`
does not read as an accident.

**Two gates, two people.** `LearningSettings.enabled` (Setup → Analyst
feedback, system admin, **default off**) decides whether corrections are
*collected*. An IRB module admin decides what is *taught*, one candidate at a
time on Content → Calibration. Neither gate alone changes what the model is
given; approval alone does not either — publishing is a second step, and the
screen counts approvals that are not live yet so nobody mistakes the one for
the other.

**Candidates come from analyst work.** `src/learning/intake.py` is the one
writer: a `modify` disposition (`api/review.py`, after its commit) and an
applied steer (`feedback/service.py::rerun_with_steer`, phase 4) each become
one pending `example_candidate` whose `situation` is what the model said,
quoted, and whose `correct_behavior` is what the analyst wrote, verbatim.
Both callers invoke it **after** their own commit and treat a failure as a
log line: the intake's PHI gate goes through the LLM gateway, which opens its
own session, and running it inside an open write transaction deadlocks
SQLite — the same constraint `rerun_with_steer` already documents. Only
review checks carry an examples slot, so a steer on a gate or a triage
classification queues nothing.

**The PHI gate runs at intake, not only at approval.** Text lifted off a
finding may quote the protocol, so `intake` clears both fields through
`promotion.run_phi_gate` before anything is stored. A correction the gate
cannot clear is recorded as a **refused** candidate — `status = rejected`,
`phi_gate_passed = False`, both texts replaced by `WITHHELD_TEXT`,
`phi_gate_note` saying why — so the admin can see a correction was made and
could not be taken, without the words being in the table. Approval runs the
gate again; two independent checks on the one boundary that matters.

**"How it will be integrated" is rendered text, not a description.**
`GET /api/admin/learning/candidates/{id}/effect` returns the example as
`sets.render_examples` writes it and the whole examples slot the check would
receive — active members plus this one, inside the fence — from
`check_shared.render_examples_slot`, the same `_block` + `_EXAMPLES_FENCE`
the runner's prompt goes through. `tests/learning/test_effect.py` holds the
slot on screen equal to a substring of the rendered check prompt, and holds
the thing the SME actually asked for: after approve + publish, the same
submission text is a different `input_hash` — a cache miss, not a replay —
because the example set is part of the prompt and the determinism cache
invalidates by construction (see "The same text returns the same answer").

**Publishing adds; pruning is deliberate.** `POST
/api/admin/learning/sets/{check_id}/publish-approved` publishes the next
version as everything the active set carries plus every approved,
unpublished candidate for that check. The explicit `POST /sets` with a
candidate list still exists and still *replaces*, which is the right
primitive for removing an example and the wrong default for "integrate this
correction".

No new event types: `learning.candidate_proposed` gained a `source` payload
key (`manual` | `disposition` | `steer`), `learning.candidate_phi_blocked`
now also fires from intake, and `learning.example_set_published` is what
publish-approved writes. Candidate prose stays out of every payload, the
same posture as `feedback_text` and `chunk_text`.

## The parser damages text, and undoing it is part of parsing

`parsing/router.py::parse_document` is the one entry point, and it now ends by
calling `parsing/normalize.py::normalize_document`. Both backends damage text,
in overlapping but not identical ways, so the repair sits above them: a
document must read the same whichever machine parsed it.

Measured on thirteen real ClinicalTrials.gov postings (2026-09-10), in order
of frequency:

- **1,760 markdown escapes.** `\_\_\_\_` where the consent form has `____`.
  A consent form is *made of* fill-in blanks and signature lines, so this
  lands hardest exactly where it matters most.
- **86 HTML entities.** `&gt;1mm` where the protocol says `>1mm`.
- **24 words split by a space.** `participa tion`, `st udy`, `m easured` —
  justified text widens the inter-word gaps until the extractor's threshold
  fires *inside* a word.

The first two are fixed at the source: `docling_parser.py` asks for
`escape_html=False, escape_underscores=False`, probing the signature first
because two docling versions ship (2.120.2 in the Apple Silicon pack, 2.73.1
on Intel, which has no newer wheel) and an unknown keyword would take parsing
down on one architecture. `normalize.py` undoes them anyway, so the older
docling still produces clean text.

**The rejoin needs two signals and neither is sufficient alone.** Spacing
says a single space is anomalous on a line whose separators are mostly two
spaces or more. The document's own vocabulary says the joined form appears
elsewhere and at least one fragment does not. Spacing alone wrecks
`the  possible release  of` — a line-wrap join arrives as a single space in
exactly the same way a split word does. Vocabulary alone fires on ordinary
prose. Together: 24 joins, 574 candidates refused, no wrong join found by
inspection. `_NEVER_JOIN` holds the handful of pairs where both readings are
ordinary English (`may be` must never become `maybe`), because the repair has
to fail toward leaving text as it is.

A fragment's own broken occurrences are discounted from its standalone count.
An extractor that splits a word once splits it every time, so `st udy` four
times makes `st` look like a word of the document and the repair blocks
itself — on precisely the documents that need it most.

**This is not cosmetic.** A model reads `participa tion` as "participation"
and quotes it back spelled correctly, so a perfectly honest evidence excerpt
stops being a substring of the document it came from. On the 2026-09-10 run a
naive substring check called 40 of 55 excerpts missing when the models had
quoted correctly and the extractor was the thing that was wrong. Downstream
that is an analyst clicking a finding and the highlight not landing.

What was repaired is recorded in `metadata["normalized"]`, so a quote that
will not highlight can be traced to the parser having rewritten the text
underneath it.

## Documents are removed, never deleted

An analyst can take a document off a study; it goes to Admin → Documents,
where an admin can restore it. `documents.removed_at` is the state.

A document that was in front of the model when a finding was made is part of
why that finding says what it says, so the row and the bytes both stay. What
removal changes is what the product *reads*, and the three read paths must
move together — `submission_text.py`, the required-docs check in
`review/runner.py`, and the requirements gaps in `api/triage.py`. A removed
document counts as **missing**, because it is: counting it as present would
let a review claim coverage from something the model never saw.

**Removal is not the only way to be attached and unreadable**, and the other
way had been missed. `assemble_submission_text` reads `deid_status == done`
documents only — correctly, since anything else either has no redacted blob
(`failed`, `running`) or has one we do not trust yet (`needs_human_review`).
The required-docs check went on counting those as present, so the one check
that could have told an analyst the protocol was absent reported it there.
Found 2026-09-10, when a 1,118,934-character protocol exceeded spaCy's limit
and dropped out of the review text.

That cause is fixed at its own layer: `deidentify/presidio_pass.py` chunks at
`DEID_CHUNK_CHARS` (100,000 — chosen for memory, well under spaCy's 1,000,000
hard limit) and reports every span in the coordinates of the whole document,
so **document length no longer decides whether a document is read at all**.
Chunks cut at a blank line, then a newline, then a space, because an entity
does not span those — that is what stops chunking from slicing a name in half.
Raising `nlp.max_length` instead would have cleared the exception and bought a
memory error on a bigger file. Under the limit it is one chunk at offset zero,
i.e. exactly the single call it always made. The *behaviour on failure* stays
what it was and is correct: a document that cannot be de-identified is
excluded from everything the product reads, never passed through un-redacted.

So the three read paths are now **one function** —
`submission_text.readable_document_kinds` — rather than three copies of a
filter that have to be remembered together. Both conditions live in it, and a
fourth reader inherits them by calling it. `tests/review/
test_unreadable_documents.py` pins the de-identification half;
`tests/api/test_document_removal.py::test_the_three_read_paths_agree` still
pins removal.

Removal is not retention. The sweeper still purges a removed document's blobs
on schedule (`test_removal_does_not_exempt_a_document_from_retention` pins
this) — retention governs how long data is kept, not who can see it.

## Attribution is a snapshot, not a join

A column that names WHO did something stores two values, written together at
the moment of the action: the acting `users.id` and the display name that id
resolved to *then*. Migration 0031 added the `*_name` half beside every actor
id and **dropped the foreign key from the id** — so a finding still says who
made it after that account is gone, and deleting a person stops raising.

Resolve names through `src/attribution.py` and nowhere else:
`actor_display_name(session, user_id)` on write, `attributed_name(snapshot,
session, user_id)` on read (snapshot first — display must not depend on the
`users` row existing). `record_event` resolves its own `user_name` from
`user_id_fk`, so audit call sites pass nothing new.

**Never put a `ForeignKey("users.id")` on an actor column.** An FK is a
standing claim that the row still exists, and all three things it can do on
delete are wrong here: RESTRICT is the bug this fixed, CASCADE deletes the
review record, SET NULL erases who made it.
`tests/attribution/test_snapshots.py` enforces this structurally — the set of
FKs to `users.id` must be exactly the four *access* ones
(`user_sessions.user_id`, `user_module_roles.user_id`,
`system_admins.user_id`, `super_admin_grants.user_id`), which are not
attribution: each row IS a live grant, and access must not outlive the
person. Deleting a user deletes those rows and nothing else.

`audit_events.user_name` is hashed with the row, but appended to the hashed
material only when it has a value — otherwise every row written before 0031
would fail verification. It is in `redact.py`'s `_IDENTITY_COLUMNS`: a
display name identifies a person at least as well as the uuid beside it.

See design.md §16.11.

## The 5-Stage Architecture

Every PR should reinforce this shape; never re-introduce a linear pipeline:

```
Stage 1 Intake → Stage 2 Jurisdictional → Stage 3 Triage → Stage 4 Review
              → Stage 5 Determination (letter → close study | PI response)
```

Stages are **applicability-tagged**, not strictly sequential. A "Not
Research" call at Stage 2 short-circuits Stages 3 and 4. Each submission
carries a `submission_stages` record per stage with state in
`{pending, applicable, not_applicable, skipped}`. See design.md §5.13.

**Five, not six, since 2026-09-14 (decision D2).** Stage 6 (post-approval)
was an enum value and a stage row with no package and no routes. Migration
0039 marked every existing `post_approval` row `not_applicable` — none
deleted; a stage row is history — and the enum, `STAGE_ORDER`, the
short-circuit tuples and the frontend stage lists lost the name.
`tests/test_five_stages.py` fails on any `post_approval` reference in `src/`
or `frontend/src/`, so it cannot come back from memory. What the SME wanted
at that point in the workflow lives in Stage 5 — see "After the letter"
below.

**The five stages are IRB Review's.** They are that module's spine, not the
application's: `modules/irb_review.py` is the descriptor that mounts them, and
an install where IRB Review is switched off runs none of them while the app
still starts, serves the admin surface, and can switch it back on. Do not add
a stage to a second module; a module that needs a workflow describes its own.

## After the letter: close the study, or the PI responds and the model re-reviews

SME round two, item 3 (2026-09-14): "at stage 5, once a determination letter
is issued, the analyst should have the option to close the study, OR to push
through a response from a PI — if an analyst wants VIA to review the
response from the PI, he/she should be able to do that."

Once the letter is confirmed the determination panel offers **Close study**
(`POST /api/studies/{id}/close`, unchanged) and **Record PI response**; before
that, neither — nothing has been issued for a PI to respond to, and closing
on an unissued determination would start the retention clock on a decision
nobody communicated. `DeterminationState.letter_confirmed` is the gate.

**A PI response is a revision with documents.** `POST /api/submissions/{id}/
determination/revision/pi-response` (multipart) opens a `pi_response`
revision (`revisions.kind`, 0039) and attaches the PI's files as documents
of the submission with `documents.revision_id` set. They are PI-authored and
may name people, so they go through parse + de-identification like any
upload, and `assemble_submission_text` labels them `PI response, cycle N` so
the model can tell a revised consent form from the one it revises. The old
summary-only revision (`resubmission`) still exists and cannot be
re-reviewed — there is nothing de-identified to read.

**The model re-runs only the originating checks.** `POST /api/submissions/
{id}/revisions/{rev}/review` (IRB Review member gate, 202 + BackgroundTask,
claims `run_progress` under `revision_review`) walks each open stipulation →
its finding → its `check_id` (`stipulations.source_check_id` /
`source_finding_id`, 0039, carried across from the draft) and re-runs that
set and nothing else, against the current documents plus the response, with
`bypass_cache=True` — a deliberate re-ask on new material. A stipulation the
analyst typed from nothing traces to no check and gets no proposal. The
results are a **second set**: `review_checks.revision_id` /
`findings.revision_id`, beside the Stage 4 rows and never in place of them.
Every Stage 4 reader filters `revision_id IS NULL` (`review_completion_state`,
`build_review_state`, `suggest_outcome`, `draft_stipulations`, the runner's
own guards), so the review's completion and the suggested outcome never
move. The one-row-per-check constraints are two partial indexes now — Stage
4's over `revision_id IS NULL`, and `(revision_id, check_id)` per re-review.

**Adequacy is proposed, never marked.** The runner writes
`stipulations.proposed_adequacy` (+ `proposed_from_check_id`,
`proposed_check_outcome`, `proposed_at`) and `review.adequacy_proposed`;
`adequacy` is written only by `mark_stipulation_adequacy` on the analyst's
action, `finalize_after_revision` reads nothing else, and a new cycle clears
the proposal with the adequacy. Hard constraint 3 is not relaxed by making
the analyst's decision easier to make. `src/review/revision_runner.py` and
`tests/review/test_revision_runner.py` are where this is pinned; the runner
reuses `review/runner.py::_run_one_check` with `revision_id` set — one
implementation of a check, two callers.

Cross-cutting subsystems land alongside that spine, and belong to no module:

- **Branding** (`src/branding/`) — institution-skin setup wizard +
  extraction pipeline. Not in any stage; gates on `BRAND_ADMIN_ENABLED`.
- **Auth** (`src/auth/`, `src/api/auth.py`) — OIDC sign-in, sessions,
  `users` table. Every API route except `/api/healthz` requires a session.
- **Settings** (`src/settings/`) — Fernet-encrypted runtime config rows
  in `app_settings`. Read/write via `src/settings/store.py` only; never
  touch the table directly.
- **Retention** (`src/retention/`) — scheduled sweeper that tombstones
  `documents.retention_purged_at` and `llm_calls.retention_purged_at`
  per the active retention policy. Audit-logged.
- **Signal** (`src/telemetry/`) — content-free cross-institutional
  signal: SME-owned suggestion catalog
  (`corpus/suggestion_catalog.yaml`), `signal.*` events riding the
  audit log, consent-gated operator-pull export. Module is named
  `telemetry` (not `signal`) to avoid shadowing the stdlib `signal`
  module under flat `PYTHONPATH=src`. See design.md §21.
- **Modules** (`src/modules/`, `src/api/admin/modules.py`) — which products
  this install runs: descriptors, discovery, `module_entitlements`, the
  install gateway and module-owned migrations. Not itself a module — it is
  what decides which ones mount, so it has to answer for an install where
  every module is off. See "Modules" below and design.md §23.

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
  of `anthropic_direct`, `anthropic_bedrock`, `anthropic_vertex`,
  `openai_direct`, `azure_openai`) and a provider-native `model=`;
  per-vendor SDK handling lives in
  [`src/llm/providers/`](src/llm/providers/). Vision calls use
  `client.call_vision()` (same audit path).
- **Citation gateway.** Every regulatory citation goes through
  [`src/corpus/loader.py`](src/corpus/loader.py). Never hardcode regulation
  text in prompts or code. Citations resolve against the **pinned local
  corpus**, not the eCFR MCP — see "MCP" section below.
- **Audit gateway.** Every `audit_events` row goes through
  [`src/audit/log.py`](src/audit/log.py)'s `record_event` — no exceptions.
  It is the only sanctioned writer: a structural test
  (`test_record_event_is_the_only_writer_in_src`) forbids constructing
  `AuditEvent` directly anywhere else in `src/`. (`src/api/studies.py`
  used to construct it directly in six places; unfixed, every database
  where a study was created would have reported a broken hash chain on
  day one.) Every writer contends on the single `audit_chain_head` row
  (`src/audit/chain.py::lock_head`) — that contention is what gives the
  hash chain a total order across concurrent `BackgroundTask` writers;
  SQLite now runs WAL + `busy_timeout` for it, and `populate_existing()`
  in `lock_head` is load-bearing (`expire_on_commit=False` session
  caching would otherwise hand back a stale head and silently defeat the
  lock). **Chaining detects modification and deletion; it does not
  prevent tampering** — anyone with database write access can rewrite
  rows and recompute hashes, and the chain verifies clean. The chain
  head embedded in every export (`audit.exported`) is the witness that
  makes an export evidence: an auditor holding an older export can show
  a later head no longer matches. Migration 0018's backfill certifies
  the table's state on migration day and nothing earlier. See
  design.md §22.
- **Module install gateway.** Every module pack that reaches disk goes
  through [`src/modules/pack.py`](src/modules/pack.py)'s
  `install_module_pack` — no exceptions, for the same reason the three
  gateways above have none. It verifies the pinned SHA-256 before anything is
  extracted and refuses a URL install without one; `tests/modules/
  test_install_gateway.py` forbids any other file in `src/` from unpacking an
  archive, writing into the modules directory, or touching `sys.path`.
- **Prompt versioning.** Prompts are versioned strings under
  [`src/llm/prompts/`](src/llm/prompts/). Bump `PROMPT_VERSION` on any text
  change.
- **Vocabulary.** *exempt*, *expedited*, *convened*, *minimal risk*,
  *greater than minimal risk*, *RNI* (Reportable New Information). Never
  *no risk* / *high risk* / *Adverse Event*.
- **"IRB application"** means the institutional partner's actual
  application form, not HRP-503. HRP-503 is a *protocol* template.

## Letters: draft, never issue

Every determination letter, jurisdictional letter, and PI communication is
a **draft** until the analyst confirms via an explicit UI action. The
audit trail records both the draft creation and the analyst's confirmation
as separate `audit_events` rows. There is no code path that exports or
sends a letter without a confirmation event in the DB.

The PI clarification letter (`src/letters/clarification.py`,
`pi_clarification.md`) follows the same rule and lives in its own table
(`clarification_letters`, migration 0027) rather than in
`determination_letters` — that FK is NOT NULL, and this letter has no
determination behind it *because that is the point*. Nothing has been
determined; the analyst is asking a question so that something can be. It
therefore carries the analyst's question, never the finding text, and says on
its face that it is not a determination.

Asking is the analyst's choice of route: the question box on a finding, or
the letter. Both read the same `findings.clarification_request`, so neither
is a second place to write the question down.

This rule extends to MVP and forever:

- `src/letters/generator.py` writes `determination_letters` rows with
  `confirmed_at = null`.
- An export endpoint refuses to render an unconfirmed letter to PDF/DOCX.
- The Stage 5 UI surfaces the confirm action explicitly; auto-confirm is
  not allowed.

## Brand kits: same draft-then-confirm pattern

Every extracted institution brand kit is a draft until the analyst
confirms in Step 4 of the `/admin/brand` wizard. `confirm_at` on
`brand_kit_versions` is null until the analyst clicks Confirm; the
server re-runs the WCAG-AA contrast check on confirm and refuses any
kit with failing tokens. Rollback via `POST /api/admin/brand/rollback/{id}`
is one DB update + an `audit_events` row.

**A fallback is recorded as a fallback** (SME round two, WP-6, 2026-09-14:
branding "fails with no error"). When the vision call fails,
`branding/pipeline.py` falls back to scraped candidates and then to a black
default — and used to show the result as if the site had been read.
`raw_kit["extraction"]` now records `status` (`ok` | `fallback_scraped` |
`fallback_default`), the failing `stage`, `error` and `error_type` on the
version itself (no migration; `raw_kit` is JSON), and `ExtractionNotice` in
the wizard shows it above the tokens. `ok` is written explicitly so a row
from before the record existed is a different fact from a good one. Confirm
stays enabled — an admin may want the scraped colours — but never without
knowing. A **render** failure writes no version: with no page there is
nothing to fall back to, and the route's 503 carries a message that, when
the headless browser is the cause, names the install step
(`extractor._browser_msg`, which now believes Playwright's own "Executable
doesn't exist" over the directory scan).

**The browser ships inside the .app (2026-09-22).** It used to download on
first use, which is a defensible trade for a setup-time feature and the wrong
one on a machine somebody is being shown the product on — a fresh install
answered "needs a headless browser" instead of extracting anything, and a
Playwright bump moved the pinned revision so a machine that *had* downloaded
one no longer had the right one. `scripts/stage_browser.sh` runs between
PyInstaller and the smoke test (so the self-test can launch what it staged)
and before signing (so the shell and its four dylibs are sealed with the
bundle); `sign_app.sh` already gives every nested Mach-O executable the
app's entitlements, which is what lets V8 allocate executable memory.

Three things about it are deliberate. **Only `chrome-headless-shell` is
staged** — since Playwright 1.49 a headless launch opens the shell, not full
Chromium, and `render_page` never launches headed; that is `_LAUNCHED_BROWSER`
in `browser_install.py`, it is what `browser_is_installed` requires, and if
anything ever launches headed both it and the staging script have to change
together. **The revision is read from the building venv's own `browsers.json`,
never pinned in the script**, because the two builds resolve different
Playwright versions (arm64 1.63 → build 1243, Intel held at 1.62 → 1234) and
the cache is per-architecture, since the same revision number names different
binaries. **The download path stays.** `resolve_browsers_path` is the one
place that chooses: the bundled copy when it is the build this Playwright
wants, the writable per-user directory otherwise — so the next Playwright
bump degrades to the old behaviour instead of shipping a browser that cannot
launch. `tests/branding/test_browser_is_bundled.py` is the joint between the
three files that have to agree and do not import each other.

Both pre-existing "vision succeeds" tests had been passing *through* that
silent fallback: their stubs used a `client_factory=` kwarg the gateway no
longer takes, and the stubbed colour equalled the fixture's `theme-color`, so
the fallback was indistinguishable from the result. They now stub the real
`provider_factory` seam and assert the stub was reached.

## Auth: a role is held in a module, and the gate is on the router

Every API route except `/api/healthz` requires a session; unauthenticated
requests get 401. The user record carries `subject_id` (the IdP's stable
`sub`), `email`, `display_name`, `institution`. It no longer carries the
role that decides anything: **`users.role` survives migration 0028 only as
a legacy column**, read by bootstrap and by that migration. Live
authorization is [`src/auth/roles.py`](src/auth/roles.py). If you find
yourself reading `users.role` to decide access, you are reading a fossil.

**A role is held *in a module*, not in the system.** `Module` is
`irb_review | consent`; `ModuleRole` is `admin | analyst`. Migration 0028
replaced the global role with `user_module_roles` — one row per person per
module, `UNIQUE (user_id, module)`, so re-granting is how a role is
*changed* and there is no precedence rule to get wrong. An analyst on IRB
Review has no business in Consent unless someone granted it. Grant and
revoke go through `grant_module_role` / `revoke_module_role` and nowhere
else; those are the only writers of that table, the same way `record_event`
is the only writer of `audit_events`.

**Super-admin is deliberately NOT a module role.** It is install-wide
vendor access and it expires. `super_admin_grants.expires_at` is NOT NULL,
so *"forever" is unrepresentable in the schema* rather than merely
discouraged by convention. An unexpired, unrevoked row **is** the
privilege: `auth.roles.active_grant` is queried per request and never
cached into the session, so a revocation takes effect on the next request
rather than at next login — a vendor whose access was pulled loses it while
still holding the page open.

**The `reviewer` role was retired (2026-09-03).** This **reverses SME ask
4.3 Q2** (2026-08-15), which asked whether a subject-matter reviewer should
be distinct from a system administrator and answered "Yes" — the reasoning
being that the person who administers the software is not the person who
decides what it is taught. The product owner reversed it once the cost was
put to them.

State the consequence, not just the change: **an institution admin now
controls what the model is taught — and since 2026-09-14 the model is
taught.** The knowledge base, the learning loop, the example sets and
removed documents are gated by `require_module_admin(Module.IRB_REVIEW)`,
and no role now separates administering the software from deciding what it
learns. With the learning loop switched on (a system administrator's
setting), every analyst correction lands in front of that admin, who
approves or rejects it having read the exact prompt text it would become.
If that ownership belongs back with the SMEs, it returns as a decision to
revisit — not as a bug. [`tests/auth/test_reviewer_role_retired.py`](tests/auth/test_reviewer_role_retired.py)
is where that is recorded, and it exists precisely so a deleted test does
not become an accident six months from now. Existing reviewers mapped to
`irb_review:admin` in migration 0028 — retired *upward*, so nobody lost
access mid-upgrade.

**Access is gated at the router, not the route.** Five factories in
[`src/auth/dependency.py`](src/auth/dependency.py), all called with
parentheses:

| Gate | Means | Applied to |
|---|---|---|
| `require_module_member(Module)` | any role in that module, or the system tier | Consent's router (`src/modules/consent/api.py`) — the module's own surface; IRB Review's queue-member router (`src/api/queue.py`: "mine", the unassigned pool, and the assignee route, whose body then divides admin-assign from self-claim) |
| `require_module_admin(Module)` | admin of that module, or the system tier | IRB Review's own content: KB, learning, removed documents, **the queue** (`src/api/admin/queue.py`) |
| `require_any_module_admin()` | admin of *any* module | the Users screen, **the audit trail**, and reading the module catalog — surfaces whose content is filtered per caller once inside, or (the catalog) grants nothing by being read |
| `require_system_admin()` | a `system_admins` row | install-wide: settings, retention, signal, components, environment, vendor, the mock-IdP directory, `system-admins`, the brand wizard, and every write on the Modules surface |
| `require_super_admin()` | a live vendor grant | **no router yet** — so `auth.superadmin_used` cannot fire; see design.md §16.4 |

**`require_install_admin()` is gone (2026-09-04) — renamed, not redefined.**
It meant admin of *any* module, so administering one product silently
conferred authority over the whole install, and three privilege escalations
arrived through it. Renaming forced all 36 call sites in `src/` (36 lines across 15 files, by
`git grep -o "is_install_admin\|require_install_admin" 1ba2cd1 -- src`) to be
re-read rather than inherit a new meaning. Its replacements are named for what they ask:
`require_system_admin()` for install-wide surfaces, `require_any_module_admin()`
for the one surface where "admin of something" was genuinely right (staffing).
The defining property of the new tier — **holding `irb_review:admin` AND
`consent:admin` is still not a system admin** — is pinned at three layers by
`tests/auth/test_module_roles.py`, `test_system_admin_grants.py` and
`test_system_admin_scope.py`. See design.md §16.2a.

**The waterfall lives on `AuthUser`, not in the gate factories.** A system
admin passes `has_module` and `is_module_admin` for every module, which is
what makes `_must_administer` (users.py) and `_authorize_group_map_change`
(settings.py) answer correctly too — both ask those methods directly from
inside route bodies. They therefore never see the 404 that hides a module
from someone with no role in it, which is right: that rule hides what an
institution bought from people who should not learn it, and the install's own
administrator is not one of them.

The audit trail moved twice on 2026-09-04 — see "The audit trail is scoped
by module" below for where it ended up and why.

The per-route `Depends(require_admin)` parameters were deleted for this —
**20** of them across `src/api/admin/`, replaced by **three** router-level
declarations now covering **84** route decorators there. (Count them from
the diff and you may get 24 or 42; those are the lines that *contain*
`Depends(require_admin)` and the lines that merely *mention* `require_admin`
— imports, prose, the alias and the old router-level declaration included.
20 is the number of actual route parameters. For the 84, the counting method
is pinned in design.md §16.4 and enforced by
`tests/auth/test_route_count.py`: the pattern must allow a prefix before
`router`, because two routers there are not named plain `router` —
`kb._context_router` and `modules.catalog_router` — and every pattern that
misses them yields 82.) The rule is stated once on
the router in
[`src/api/admin/__init__.py`](src/api/admin/__init__.py), so a route added
to one of those files inherits its file's rule without anybody remembering
to decorate it — which is the difference between a rule and a habit.
`tests/auth/test_router_scoping.py` holds that line. The IRB router is a
*sibling* of the install router, not a child: a FastAPI child cannot loosen
a dependency its parent declares, so nesting would silently keep the
stricter gate.

**404 versus 403 divides on knowledge.** No role in a module → **404**: an
institution that did not buy Consent should not learn it exists from an
error code. In the module but not admin → **403**: an analyst already knows
the module exists, so hiding it buys nothing and only confuses.

**Identity arrives through a seam.** [`src/auth/providers/`](src/auth/providers/)
defines an `AuthProvider` protocol whose whole job is to yield one
`ExternalIdentity` (`subject_id`, `email`, `display_name`, `groups`).
group → role mapping lives **outside every provider**, in
[`src/auth/mapping.py`](src/auth/mapping.py), because what an institution's
group names mean is the institution's decision, edited by an admin — not a
provider's business. `auth.mapping.apply_group_map` is what WRITES that
decision, and **both** provisioning paths call it — the `/api/auth/callback`
round trip and the `Authorization: Bearer` path in
`auth.dependency._get_or_create_user`. Only the first did until 2026-09-04,
which made "a federated login is a second door" true for `mock` and false for
`oidc`. Three implementations ship: `mock`, `oidc`, `local`.

**`/api/auth/callback` answers differently per provider**, and it is
unauthenticated, so what it does is entirely the provider's answer to "who is
this request from": `mock` spends a one-time code; `oidc` exchanges a valid
bearer token for a browser session; `local` returns **501**, because there is
no round trip to finish. `local` used to accept the caller's own `irb_session`
cookie and mint a fresh one from it — unlimited session renewal without
re-authentication, on the provider an unconfigured install actually runs.
`mock` is covered by `tests/mockidp/test_oidc_roundtrip.py`; the other two,
which had no coverage at all, by `tests/auth/test_callback_providers.py`.
**SAML is a reserved slot, deliberately unwritten** — building it blind
produces code that looks finished and fails on first contact with a real
IdP; what makes SAML cheap later is this seam, not a speculative
implementation.

`mock` is a real in-process OIDC IdP with **its own SQLite database**, so
the login round trip under test is the same dance as production rather than
a stub. It is fail-closed twice over: it is the *default* value of
`AuthSettings.provider`, so it additionally requires `MOCK_IDP_ENABLED`,
and an install that configured nothing falls back to `local` — the offline
desktop credential — rather than to a demo IdP that mints its own users.

**`PATCH /api/admin/users/{id}/role` returns 501.** It wrote a column that
no longer affects access, so demoting someone looked like it worked and did
nothing; 501 rather than 404, because the endpoint is not gone and the
request is not malformed — the operation is no longer implementable in
those terms. Real grant and revoke are `PUT` / `DELETE
/api/admin/users/{id}/modules/{module}`, which refuse with **409** rather
than leave a module with no administrator. That refusal is enforced inside
`grant_module_role` / `revoke_module_role`, not only at the route, because
a federated login is a second door: a group reassignment in the
institution's IdP would otherwise demote the last admin with nobody at a
keyboard to refuse it. On the `idp` path the refusal is caught and logged
inside `apply_group_map` — a directory edit must not fail someone's login,
only fail to demote them.

**A refusal is audited when it is news.** `apply_group_map` runs on every
bearer request (not once per login), so a directory that calls a module's last
administrator an analyst re-decides the same refusal on every request that
person makes. `auth.module_role_lockout_refused` is therefore written once per
standing misconfiguration for the `idp` source and every single time for a
source with a person behind it (`auth.roles._refusal_is_news` /
`_AUTOMATIC_SOURCES`). For the same reason the last-admin count is read
unlocked on the refusing path and the write lock is taken only when a demotion
is about to be ALLOWED — refusing on a stale count is fail-closed, allowing is
not.

**`PUT /api/admin/settings/auth` needs a system admin, and still runs two
field-level gates underneath.** Everything in the group except `group_map`
decides who someone IS — identity is keyed on the OIDC `sub` alone, so
repointing `oidc_issuer` at a directory you control is equivalent to granting
yourself every role in the install — and `group_map` is a standing grant that
`apply_group_map` turns into `user_module_roles` rows on every request. Both
were reachable by an admin of any module until the system tier landed; the
router now refuses a module admin before either gate runs. The gates stay
because neither is the router's to state: `_authorize_group_map_change` is per
module (a system admin satisfies it by the waterfall) and
`_authorize_identity_change` is the rule written where the fields are. Pinned
in `tests/auth/test_system_admin_scope.py`, HTTP for the reachable directions
and at the function for the one the router now hides.

**Sessions renew by sliding, on an authenticated request.** `POST
/api/auth/session/renew` extends `user_sessions.expires_at` when the caller's
live session is within `SESSION_RENEW_WITHIN` (7 of the 30 days) of expiring.
It requires a valid session — expired and revoked ones answer 401 and are
never resurrected — and the threshold is what keeps it from being a write per
request. `/api/auth/callback` stays **501** under `local`: it is the OIDC
redirect handler, and the renewal that used to fall out of it was
unauthenticated and minted a fresh session from any cookie it was handed.

**`BOOTSTRAP_ADMIN_EMAIL` after install is an operator decision.** While it is
set, whoever controls that address becomes an administrator on sign-in if the
install has none — since 2026-09-04 that promotion grants the system tier as
well as `irb_review:admin`, because a module admin who cannot configure the
install has not been let back in. The door was deliberately NOT widened to
fire when the install has module admins but no system admin: that would make
control of one email address control of any install, a larger hole than the
lockout it would fix. Recovery from a lost system tier is the vendor grant or
direct database access. The product cannot reach that state (the last-admin guard),
but a restored database or a hand-run DELETE can — which is why it is also the
only lockout recovery left: there is no per-user delete, `POST /api/auth/setup`
404s forever once any user exists, and vendor super-admin is granted by the
institution, never self-granted. Unset it and accept that recovery means
database access, or leave it set and treat the address as a credential. See
`src/auth/bootstrap.py`'s docstring; what is not defensible is leaving it set
by accident.

**`users.role` is written, shown, and read by nothing.** Migration 0028
replaced it with `user_module_roles` but did not drop it, and
`grant_module_role` / `revoke_module_role` never mirror into it — so demote
an administrator and the column says `admin` forever. `auth/bootstrap.py`
stopped consulting it on 2026-09-04 (a column conferring nothing must not
answer "does this install have an administrator"), and
`tests/auth/test_legacy_role_column.py` holds the structural half: **every
`.role` attribute read in `src/` is one of a short list traced by hand**, and
exactly one of them touches `users.role` at all (the Users list rendering it).
No test can tell an access decision from any other expression — the judgement
is a human one, made per listed read, and the test is what forces it to be
made again whenever the list would change. It said "no module decides access
from it" before 2026-09-04 while matching literally nothing: the old matcher
required the string `User.role`, which appears nowhere in `src/`, and could
not see `user.role` even in principle.

## The audit trail is scoped by module

`audit_events.scope` (migration 0030) is either a `Module` value or the
literal `install`. It is what makes one table serve three readers without
serving each of them everything.

**Derived at the write, never passed in.** `record_event` stamps
`scope_for_event_type(event_type)` and has no `scope=` parameter — the same
single-writer discipline the chain has, for the same reason: a hundred call
sites are a hundred chances to be wrong, and a row visible to the wrong
people is not a bug anyone reports. The table is keyed by the WHOLE event
type, not by its prefix (see :1110 and `audit/scope.py`'s docstring for why a
prefix was not small enough), and lives in
[`src/audit/scope.py`](src/audit/scope.py); `tests/audit/test_scope.py` scans
`src/` by AST and fails on an event type with no entry, on an entry no event
type uses, and on a `record_event(event_type=<not a literal>)` the scan cannot
resolve. **Adding a `consent.*` event and its `EVENT_SCOPES` entry belongs in
one commit** — the structural test will stop you otherwise, and that is the
guard working.

**An unknown prefix falls to `install`**, which is fail-closed: install rows
are the system administrator's alone, so a forgotten classification hides a
row rather than showing one.

**Reads filter, and there is one read path.** `AuditFilter.scopes` rides
`audit/query.py`'s single builder, so browse, summary, facets and all three
export formats inherit the rule by construction. `api/admin/audit.py::_filter`
sets it from `visible_scopes(current_user)` and never from the query string.
`None` means unrestricted and `[]` means nothing — `build_query` tests
`is not None`, because a truthiness test would hand the whole table to exactly
the caller entitled to none of it.

**Who sees what:** a system admin, everything. A module admin, their own
module(s) and *never* `install` — no combination of module admin roles adds up
to the install, which is the property the system tier exists to make true. An
analyst, nothing (and they are refused at the door as well).

**The chain is not involved.** `scope` is not hashed, which is what let 0030
add it — and let its backfill rewrite the column on every existing row —
without invalidating history. `build_manifest` still verifies the whole table
for every caller, so a scoped export shows only permitted rows while
witnessing that the entire log is intact.

**The accepted cost** (product owner, 2026-09-04): a module admin cannot see
install-wide events, `llm.*` included — so not even the record of the calls
their own module's reviews made, since the same gateway serves branding vision
calls. If it becomes a real complaint the fix is a third scope, not a widening
of this one.

**There is no `OPEN-B1` marker in `src/`** — only B2 and B3 — and there was
none on `main` either, so this was never a marker this branch removed. The
access half of what it described is done: `src/web/brand_routes.py`'s
`admin_router` carries `Depends(require_system_admin())`. `BRAND_ADMIN_ENABLED`
remains beside it and is not a placeholder for that check: it decides whether
the wizard is mounted at all, is checked first so a disabled wizard is a 404
rather than a 403, and whether an institution wants the wizard present is a
product question, not an open dependency.

## Modules: a product is code plus an entitlement

**Two facts decide whether a module runs, and they have two mechanisms.**
Code **present** — bundled in the release or installed under
`registry.installed_root()` — is `registry.discover()`. **Entitled** — a row
in `module_entitlements` (migration 0032) saying yes — is
`entitlement.is_enabled()`. `registry.active()` is the conjunction and the
only thing [`src/app.py`](src/app.py) asks. **No row means OFF**: nothing is
seeded, so a customer who did not buy Consent has its code on disk and no
entitlement, which is off.

**An install that predates the module system keeps its module.** Migration
0036 backfills an `irb_review` entitlement where the database already holds
users or studies. Every path that switches a module on
(`ensure_first_run_entitlement`, four call sites) fires when a user is
*created* or bootstrap-promoted, so an install that already had an
administrator passed none of them: found 2026-09-13 on a real machine whose
database sat at 0027, upgraded cleanly, and came up with `registry.active() ==
[]` — the admin surface mounted, the product did not, and `/api/studies` fell
through to the SPA static mount, which serves GET and refuses everything else.
The reported symptom was a **405 on creating a study**. The backfill fills an
absence only: a database with no users and no studies is a new install and is
left to first run, a module somebody deliberately switched off stays off, and
Consent stays off because shipping code has never been what decides whether a
module runs.

**A disabled module 404s, and that is the point.** Nothing is mounted, so
there is no route to refuse; a 403 would tell the caller the feature exists.
That holds for a system administrator too — the absence is structural, not a
gate being strict. `_mount_active_modules` runs at app construction (discovery
imports code, and FastAPI has no supported unmount), so **enabling takes
effect at the next process start**, and the enable endpoint says so in its
response.

**A module is a descriptor, not a directory.** `ModuleDescriptor`
(`src/modules/__init__.py`) carries id, display name, routers, nav entries and
an optional `migrations_dir`. Extracting a module system from a one-module app
was affordable only because it cost zero file moves: `modules/irb_review.py`
names the routers `api/` already defined, and its `migrations_dir` is `None`
because IRB Review's tables were created by the core chain and always will
have been.

**Two delivery routes, one discovery.** *Bundled* code ships inside the
release under `src/modules/<id>/`; *installed* code lands under
`installed_root()` — `MODULES_DIR`, else `IRB_DATA_DIR/modules`, else
`~/Library/Application Support/IRB Explorer/modules` on macOS, else
`STORAGE_DIR/modules`. Bundled always beats installed. An installed pack is
imported **by file location** under a private module name — never by putting
its directory on `sys.path`, which would let a pack named `consent` claim that top-level
name for the whole process (the same shadowing problem `PYTHONPATH=src` and
the `telemetry` rename exist to avoid). A pack that will not import is skipped
with a warning, not fatal: a half-downloaded Consent must not take IRB Review
down with it.

**Install gateway.** [`src/modules/pack.py`](src/modules/pack.py)'s
`install_module_pack` is the **only** way a module's code reaches disk — the
fourth gateway in this codebase, beside `llm/client.py`, `corpus/loader.py`
and `record_event`, and here for the same reason: an unverified install is
never a decision somebody makes, it is a second code path that skipped a check
the first one does. It verifies, in this order and all *before* anything
existing is touched: a URL install has a pinned SHA-256 in the catalog (refused
here, not at the caller); the checksum matches, on every install including a
reinstall or an upgrade; the archive format and every member; the layout (a
package root, and `migrations/` carrying version scripts only — an `env.py` in
a pack is a way to reach the core chain). Only then does
`archives.install_archive` swap the tree in by rename. `tests/modules/
test_install_gateway.py` makes that a rule rather than a docstring: nothing
else in `src/` may unpack an archive, write into the modules directory, or put
a path on `sys.path`, and a fourth rail reads the gateway's own AST so the
checksum cannot become conditional. **Verified means "these are the bytes the
catalog named", never "this archive is trustworthy"** — signing is the next
layer and is deliberately out of scope, so until it exists the trust boundary
is whoever controls the catalog URL.

**Module-owned migrations are a second chain, not a branch.**
`modules/migrate.py` runs a pack's version scripts under
`alembic_version_<module id>`, through the one shared env at
`src/modules/_alembic/`. Not an alembic branch: branches share a single
version table and need merge revisions, which is exactly the entanglement a
separately-sellable module must not create. `alembic upgrade head` and `make
db-upgrade` move core and nothing else — a module's schema is applied by
enabling it. Six rails in `tests/modules/test_structural_rails.py` (one test
each, `test_rail_*`) hold the separation: every module table carries its
module's prefix (`consent_`); no core migration references a module table
(rail 2), no core model FKs one (2b), no core model declares one (2c); every
module chain has its own version table (3) and is not a branch of core (3b).
Rail 2 is the one that could only ever fail in the field — a core migration touching a module's table works perfectly on
the machine doing the reviewing.

**Nothing drops a module's tables. Ever.** Disabling unmounts routers;
uninstalling removes code. Neither touches schema, and there is no
`downgrade_module` — a module switched back on must find its data where it
left it, and a determination that relied on it still has to be explicable.
Retention governs how long data is kept; uninstalling is not retention. This
is the same rule documents live under.

**Uninstall means "stop running this", including where we cannot delete the
bytes.** An installed pack's directory is deleted. A bundled module's code is
in the release — unremovable in the signed `.app` and wrong to delete anywhere
else — so `registry.mark_uninstalled` writes a marker that takes it out of
discovery: nothing mounts, the endpoints 404, and the screen says "not
installed". IRB Review is `PERMANENT_MODULE` and behaves identically from
outside; that the release still carries its bytes is our release-engineering
detail, not a fact the institution has any use for.

**The catalog is a sales surface, not an entitlement.**
`corpus/module_catalog.yaml` is the release's default answer and
`MODULE_CATALOG_URL` (or `catalog_url` in that file) is the live one, fetched
and validated by `POST /api/admin/modules/catalog/refresh` before it replaces
the cached copy. The whole catalog is listed to **any** administrator,
including modules the institution has not bought — showing them is how an
administrator learns those modules exist — and every row reports **five**
separate facts, because they fail independently and a combined status hides
which one is false: `installed` (the code is here and not removed),
`code_present` (the code is reachable at all — differs from `installed` only
on a row somebody removed, and is the difference between needing the pack back
and needing a click), `enabled` (an entitlement row says yes), `availability`
(anybody has ever decided about this module), and `installable` (a pack could
be installed *here* — false for a catalog entry a later release will carry,
which both install endpoints 404 for). The fixes are a deployment, a click,
and a purchase order. An unowned row is greyed on screen and its action reads
"Add to this install" rather than "Enable" — presentation only; the control
stays live, because enabling is what creates ownership, and the server never
consults `availability`. A module whose migrations refuse is a 422 carrying
alembic's own words (`activation.ModuleMigrationError`), never a 500: install →
migrate → entitle means that failure leaves the module off and the app serving.
Reading the list is `require_any_module_admin()`
(`catalog_router`); every write — enable, disable, install, uninstall, catalog
refresh — is `require_system_admin()`. An unowned module is still not mounted,
so listing it grants nothing. The pack format, the catalog entry shape and how
`MODULE_CATALOG_URL` is configured are written down for module authors in
[`docs/MODULE_PACKS.md`](docs/MODULE_PACKS.md).

**Nav is server data.** `GET /api/modules` returns the active modules *this
caller holds a role in*, with the `NavEntry` list off each descriptor;
`AppShell.tsx` renders that. The frontend used to keep its own map of modules
and routes, which knew nothing about entitlement and so offered links to
routes that 404'd.

## eCFR MCP: refresh-only

The system uses an [eCFR MCP server](https://github.com/1102tools/federal-contracting-mcps/tree/main/servers/ecfr-mcp)
(`uvx ecfr-mcp`) for **corpus refresh and change detection only**. It is
**not** in any runtime hot path:

- The Anthropic Messages API is **not** given access to MCP tools. The
  LLM tool surface during reviews is fixed and deterministic.
- Stage 2 gates, Stage 4 checks, Stage 5 letters and the Stage 5 re-review
  all read the **pinned local corpus** under `corpus/cfr_45_46/` directly.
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
- **Theming.** Tailwind tokens reference CSS variables
  (`hsl(var(--primary))` etc.). `<ThemeProvider>` in `main.tsx` fetches
  `/api/brand/active` on boot and injects the CSS variable block into
  `:root`. Defaults in `index.css` keep the app rendering when no brand
  kit is set up.
- **Type generation:** `npm run gen:api` runs `openapi-typescript`
  against `http://localhost:8000/openapi.json` →
  `frontend/src/api/types.gen.ts`. Re-run after backend Pydantic model
  changes.
- **No HTML responses from FastAPI.** Backend is JSON-only; the React
  app + a static-files mount cover everything else.
- **PDFs:** Use `react-pdf` for source-document highlighting in Stage 4.
  Never embed regulation text in components — fetch it via the API
  (which proxies the corpus loader).
- **Accessibility:** native `<select>` elements need both `aria-label`
  and `title` so axe/forms doesn't flag them. The shadcn `Select`
  primitive is a real native select that passes both through. See
  `frontend/src/pages/AdminPage.tsx` for the pattern.

## Hard constraints (design.md §3.3)

Wired into code, not prompt-discipline:

1. **No hallucinated regulatory citations.** `python -m
   corpus.check_mapping validate` exits non-zero on any unresolved
   citation; same logic runs in the pytest suite.
2. **No finding without paired evidence.** Schema enforces excerpt +
   citation (exercised by R5 Stage 4 findings — every `Finding` carries
   `evidence_excerpt` + `citation_section_id`).
3. **No automated determination.** Multiple HITL gates: jurisdictional
   gate decisions (R3), triage classification (R4), finding
   dispositions (R5 — every Stage 4 finding is analyst-dispositioned;
   the runner only proposes), determination outcome (R6), letter
   confirmation (R6).
4. **All LLM calls audit-logged.** Includes vision calls for branding
   extraction.
5. **Vocabulary discipline.**
6. **Letters are drafts until confirmed.**
7. **Brand kits are drafts until confirmed** (WCAG-AA re-checked
   server-side at confirm time; refuses any failing token).
8. **Stage applicability is tracked, not implicit.** Recording
   `not_applicable` is required when a stage is short-circuited.
9. **No protocol content in the signal stream.** `signal.*` events and
   the export bundle carry catalog IDs, enum codes, integer counts, and
   hash references only — enforced by schema (`extra="forbid"`, no
   free-text fields) + structural tests, not prompt discipline.

## Test fixtures

- Binary fixtures (`*.pdf`, `*.docx`) are gitignored.
- Each fixture directory tracks `README.md` (source URLs, role of each
  file) and `CHECKSUMS.txt` (SHA-256).
- `make fixtures` re-downloads everything fresh and verifies checksums.
- The corpus itself (`corpus/cfr_45_46/`) is **committed text**,
  refreshable via [`scripts/refresh_corpus.py`](scripts/refresh_corpus.py)
  (which uses the eCFR MCP).

## Dependencies: the dev venv tracks what CI resolves

Nothing is pinned, so `pip install -e ".[dev]"` resolves to whatever is
current — and a venv built months ago is not that. On 2026-08-17 the two were
97 packages apart, and one of those gaps cost a day: FastAPI moved 0.136 ->
0.141, `include_router` stopped copying routes onto the app and started
appending one opaque `_IncludedRouter`, and a test that walked `app.routes`
concluded the app served nothing. It failed only in CI, which made it look
like 68 broken endpoints instead of one changed API.

To re-align a stale venv:

```bash
.venv/bin/pip install --upgrade --upgrade-strategy eager -e ".[dev]"
.venv/bin/pip check                      # must report no broken requirements
PYTHONPATH=src .venv/bin/pytest -q       # PYTHONPATH is load-bearing, see below
```

Two things to know when you do:

- **`transformers` may or may not match CI on macOS — it depends on which
  `docling-ibm-models` you have.** Up to 3.14.0 it capped transformers at
  `<5.9.0` for `sys_platform == "darwin"` only, so CI got 5.15 while macOS got
  5.8 and forcing CI's version made `pip check` fail. Upstream lifted that on
  the version CI now resolves: both bounds are `<6.0.0`. So a current venv
  matches CI and a drifted one still does not — check the installed bound
  before concluding anything. `tests/test_transformers_platform_cap.py` asserts
  the part that is true either way: macOS's ceiling is never *higher* than
  everywhere else's.
- **An in-place upgrade can leave `docling` half-installed.** `docling` and
  `docling-slim` both write into `site-packages/docling/`, and uninstalling the
  old version deletes files the new one already wrote — so
  `docling.document_converter` goes missing and `parsing/router.py` silently
  falls back to the native parser. A *clean* install (CI, the Docker image) is
  unaffected. Repair with
  `pip install --force-reinstall --no-deps docling-slim==<version>`.

**Reproduce CI in Docker before chasing a CI-only failure.** It takes two
minutes and it is the same environment:

```bash
docker run --rm -v "$PWD":/work -w /work python:3.12-slim \
  bash -c 'cd /work && pip install -q -e ".[dev]" && PYTHONPATH=src pytest -q'
```

`.venv-x86` is NOT part of this. It is the Intel build's separately pinned
stack (torch has no Intel-Mac wheel past 2.2.2) — see docs/BUILD_RELEASE.md.

### `PYTHONPATH=src` decides who owns a name

`src/ecfr_mcp/` and `src/federal_register_mcp/` are ours, and `ecfr-mcp` /
`federal-register-mcp` are also PyPI distributions this project depends on
(invoked via `uvx` for corpus refresh). Both install a top-level package with
exactly our name. `PYTHONPATH=src` is what makes ours win; without it,
`from ecfr_mcp.client import ...` resolves to the vendor's package and fails
with a `ModuleNotFoundError` that says nothing about why.
`tests/test_module_shadowing.py` turns that into a sentence. Same class of
problem as naming the signal subsystem `telemetry` to dodge the stdlib
`signal` module — except this shadow points the other way.

## Test isolation

[`tests/conftest.py`](tests/conftest.py) has an autouse fixture
`isolated_database` that gives every test its own temp SQLite file and
`STORAGE_DIR`, applies all alembic migrations, and resets the engine
after. The dev DB at `./irb_explorer.db` is never touched by the suite.

**Important gotcha:** the dev DB is NOT auto-migrated when you pull new
code that adds migrations. After pulling, run `make db-upgrade` against
the dev DB or you'll see 500s on routes that touch new tables
(`institution_brand`, `users`, `app_settings`, etc.). Tests pass
regardless because the fixture applies migrations to a fresh temp DB.

## Pipeline orchestration

[`src/pipeline.py`](src/pipeline.py) provides `parse_and_deidentify` plus
short-circuit helpers for the applicability model. Runs as a FastAPI
BackgroundTask; swaps to Arq at R8. The Stage 4 review runner
([`src/review/runner.py`](src/review/runner.py),
`run_review_and_finalize`) is likewise a BackgroundTask queued from the
POST run endpoint; it surfaces signals `review.check.{check_id}` per
LLM check and `review.required_docs` for the deterministic
required-docs check.

Branding extraction has its own pipeline at
[`src/branding/pipeline.py`](src/branding/pipeline.py):
`extract_and_score(url) → version_id`. Runs synchronously from the
`/api/admin/brand/extract` endpoint (will move to background-task at R8
alongside the parsing pipeline).

When you add a stage transition (any code path that flips
`submission_stages.applicability`), record an `audit_events` row with
`event_type` namespaced under the stage (e.g. `juris.run_failed`,
`juris.gate_ran`, `juris.gate_failed`, `juris.gate_decided`,
`triage.proposed`, `triage.run_failed`, `triage.classified`,
`study.closed`, `review.check_ran`, `review.check_failed`,
`review.run_failed`, `review.required_docs_checked`,
`review.finding_dispositioned`, `review.finding_reopened`,
`review.clarification_letter_drafted`,
`review.clarification_letter_confirmed`,
`review.assigned`, `review.reassigned`, `review.unassigned` — the last three
emitted only from `src/review/assignment.py`, the single writer of the
assignee columns; a re-assignment to the person who already holds it writes
nothing, and payload `source` is `"admin"` or `"self_claim"` —
`review.revision_reviewed` (revision, checks re-run, findings produced) and
`review.adequacy_proposed` (stipulation, proposed value, originating check,
its outcome) — both from the Stage 5 re-review; `review.check_ran`,
`review.check_failed`, `review.required_docs_checked` and `review.run_failed`
now carry `revision_id` (null for Stage 4) —
`kb.conflict_detected` (one per conflict, at detection), `kb.conflict_checked`
(one per document, carrying status, counts and token spend),
`kb.conflict_confirmed`, `kb.conflict_dismissed` (payload `reason` is the
administrator's words and is dropped from redacted exports) —
`determination.outcome_chosen`,
`study.document_removed`, `admin.document_restored`,
`stage.applicability_activated`, `stage.applicability_short_circuit`,
`stage.applicability_override`).
Branding events follow the same pattern: `brand.extract_started`,
`brand.extract_completed`, `brand.extract_vision_failed`,
`brand.token_chosen`, `brand.kit_confirmed`, `brand.kit_rolled_back`,
`brand.drift_detected`. Signal events likewise:
`signal.suggestion_surfaced`, `signal.suggestion_dispositioned`,
`signal.consent_recorded` — emitted only via `src/telemetry/emit.py`
(the consent event via `src/api/admin/signal.py`).

Identity and access changes are namespaced under `auth.`:
`auth.superadmin_granted`, `auth.superadmin_used`,
`auth.superadmin_revoked` (`src/api/admin/vendor.py`, `_used` from
`require_super_admin()` in `src/auth/dependency.py`);
`auth.module_role_granted`, `auth.module_role_changed`,
`auth.module_role_revoked`, `auth.module_role_lockout_refused` — all four
emitted only from `src/auth/roles.py`, the same single-writer discipline
`record_event` has. `_granted` vs `_changed` divides on whether a role
already existed, and re-granting the role someone already holds writes
**nothing**: otherwise every federated login would rewrite the row and bury
the real change under a stream of identical events. Payload `source` is the
provenance — `"idp"` means the claims decided it and no person did, which is
why `granted_by` is null there rather than misleadingly blank.

There is deliberately **no `auth.superadmin_expired`**. Expiry is a clock
fact, not an act anyone performs; a background job existing only to log it
would be the wrong shape. `_used` says when vendor access was exercised and
`expires_at` says when it lapsed, which is what an auditor actually asks.
(The identity spec §6 lists four event types — the spec is what is wrong
here, not the code.)

Which products this install runs is namespaced under `module.`:
`module.enabled`, `module.disabled`, `module.uninstalled`,
`module.installed`, `module.install_failed`, `module.migration_failed`
(the first three and the last from `src/modules/activation.py`, the install
pair from `src/api/admin/modules.py`) and `module.catalog_refreshed`. They are
written by the activation layer rather than by `entitlement.set_enabled`,
which says nothing on purpose: an event written where the boolean flips would
claim a module went live before the schema behind it existed. All of them are
**install-scoped** despite naming a module in their payload — which products
an institution has switched on is a fact about the install, and the act is a
system administrator's. The mock IdP's directory logs `mockidp.user_added` /
`mockidp.user_removed`, and ML packs `mlpack.install_started`,
`mlpack.installed`, `mlpack.install_failed`, `mlpack.removed`.

**Every event type must be classified in
[`src/audit/scope.py`](src/audit/scope.py)** — per event type, not per
prefix — or `tests/audit/test_scope.py` fails; a stale entry for an event type
nothing emits fails it too. Adding an event and adding its scope are one
change.

The audit trail also
logs its own egress: `audit.exported`, recorded by
[`src/api/admin/audit.py`](src/api/admin/audit.py) on every export
(CSV/JSONL/PDF, full or redacted), payload carrying `format`,
`redaction`, `row_count`, and the chain `head_hash` the export was
pinned to.

## When to leave a marker

When you encounter behavior that depends on an open dependency
(design.md §10), leave a `# OPEN: <which question>` comment instead of
guessing. With the SME cycle closed, most such dependencies are now
engineering decisions to make and document rather than questions to
file. Active markers:

- `OPEN-AUDIT-SCOPE` — **closed 2026-09-04 by migration 0030.** Kept here
  only so the closure is not re-opened from memory: `audit_events.scope`
  exists, `record_event` derives it, the reads filter on it, and the surface
  is back on `require_any_module_admin()`. See "The audit trail is scoped by
  module" above. No marker remains in `src/`.
- `OPEN-B2` in `src/branding/extractor.py` — brand-guidelines PDF
  parsing currently falls through to the existing PDF parsing infra; a
  dedicated SOP-style prompt would lift extraction quality.
- `OPEN-B3` in `src/branding/extractor.py` — non-Latin / RTL
  institutional sites may need self-hosted typography this extractor
  does not yet vet.
- `OPEN-PG` in `src/audit/chain.py` — **closed 2026-08-04 for the code
  path it named, and this entry is kept only so the closure is not
  re-opened from memory.** `.github/workflows/tests.yml` runs the *whole*
  suite twice on every push — once on SQLite, once against a Postgres 17
  service via `TEST_DATABASE_URL`, which `tests/conftest.py` switches the
  `isolated_database` fixture onto — so `lock_head()`'s `SELECT ... FOR
  UPDATE` branch executes, and `test_concurrent_writers_do_not_fork_the_
  chain` (the test that earns the whole function) passes against real
  Postgres with 20 concurrent writers and no forked chain. Locally:
  `make test-pg-docker`. `src/audit/chain.py` records the same correction
  at the branch itself; full notes in `docs/postgres.md`. **Still genuinely
  open:** the genesis-row insert below that branch remains unsynchronised
  on Postgres — two writers racing there would collide on `id=1`. Left
  deliberately un-papered-over, because the condition is unreachable on any
  database migration 0018 has touched and a silent upsert would hide a
  broken migration state.
- **CLOSED 2026-09-04 (migration 0031): `--reset-admin` and the missing
  per-user delete.** Kept here so the closure is not re-opened from memory.
  Seven pre-0028 tables FK'd `users.id` with no cascade, so `delete(User)`
  raised on any install whose admin had actually used the app. The product
  owner answered the question that had kept it open — what happens to a
  submission whose analyst is deleted — with **snapshot the actor, don't join
  to them**: every actor column now stores the acting `users.id` AND the
  display name it resolved to at write time, and the FK is gone. See
  "Attribution is a snapshot, not a join" above and design.md §16.11.
  **Still open, and it is a product surface rather than a schema problem:**
  there is no per-user delete *endpoint*. The schema no longer refuses one;
  nobody has built it. §16.11 says what it would have to delete.
- `src/parsing/vision_fallback.py` — `NotImplementedError` until LLM
  client exercise.

## Common operations

```bash
make install                     # one-time per clone
make fixtures                    # idempotent; verifies checksums
make refresh-corpus              # operator-driven; uses eCFR MCP
make verify-corpus-current       # drift check (informational only)
make verify-brand-current        # brand drift check (informational only)
make db-upgrade                  # alembic upgrade head — run after pulls!
make dev                         # uvicorn reload on :8000
cd frontend && npm run dev       # Vite on :5173 (proxies /api to :8000)
make test                        # full Python suite (2569 tests)
cd frontend && npm run typecheck # frontend type check

PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
PYTHONPATH=src .venv/bin/python -m telemetry.check_catalog validate

# Setup wizard for institution branding (after first deploy):
#   export BRAND_ADMIN_ENABLED=true
#   visit http://localhost:5173/admin/brand
#   walk URL → extract → confirm tokens → confirm activation
```

## Docker build

The production image is multi-arch (linux/amd64 + linux/arm64) and
CPU-only (no CUDA). `Dockerfile` installs `torch` + `torchvision` from
`https://download.pytorch.org/whl/cpu` before the main project install
runs, so docling's transitive torch dep is already satisfied and the
~4 GB CUDA stack is skipped. See PR #6.

`.github/workflows/build-image.yml` runs on every push to `main` and on
`v*` tags. Tag pushes additionally get a cosign-signed bundle (keyless
OIDC via GHA — see workflow comments for the verify one-liner). The
runner runs `jlumbroso/free-disk-space` ahead of the build to make room
for the ML deps (scikit-learn, spacy, Pillow, etc.).

**Modules in the image.** A bundled module needs no installer: its code is
under `/app/src/modules`, copied with the rest of `src/`, so an image update
*is* the install and `registry.discover()` finds it on the next start. Only
the entitlement row decides whether it then mounts. Verified 2026-09-05
against a locally built `--target runtime` image on linux/arm64 — both bundled
modules discovered with `/var/lib/irb-explorer/data/modules` not existing at
all, nothing mounted until entitled, Consent's chain applied under
`alembic_version_consent` while core's `alembic_version` did not move, and
disabling unmounted the routes without dropping `consent_documents`. The
cheap version of that check:

```bash
docker run --rm <image> python -c \
  "from modules.registry import present; print(sorted(m.value for m in present()))"
```

Installed packs land in `$STORAGE_DIR/modules` — inside
`/var/lib/irb-explorer/data`, which the image now declares as a `VOLUME` and
`docker-compose.yml` already mounts. There is deliberately **no** nested
`VOLUME` on `.../data/modules`, though the module plan called for one: a
nested anonymous volume is mounted over the operator's own mount of the
parent, so packs would land somewhere nobody mounted and vanish on the next
container recreation. The Dockerfile says so at the line.

## Files Claude Code should not touch without confirmation

- `corpus/cfr_45_46/*.md` — committed regulatory text. Refresh via
  `make refresh-corpus`, never hand-edit. SME owns content review.
- `corpus/check_to_section.yaml` — product knowledge owned by the SME.
  Code changes are fine; *citation list* changes need SME sign-off.
- `corpus/suggestion_catalog.yaml` — suggestion-ID taxonomy + reason
  codes; SME-owned content review (same class as check_to_section.yaml).
  Code may regenerate/extend it via PRs, but changes to the ID list or
  reason-code list need SME sign-off.
- `corpus/ml_packs.yaml` — optional ML-pack catalog (id/version/url/sha256).
  Engineering owns the mechanism; the id/version list + pinned checksums are
  release-managed (fill `sha256` before publishing a pack URL).
- `corpus/module_catalog.yaml` — which products exist and where each pack
  lives (id/name/description/version/url/sha256, plus `catalog_url`). Same
  class as `ml_packs.yaml`: engineering owns the mechanism, the entry list and
  the pinned checksums are vendor-owned and release-managed. Fill `sha256`
  before publishing a `url` — an unpinned URL install is refused, by design.
- `corpus/cfr_45_46/_meta.yaml` — corpus pin date. Updated by
  `scripts/refresh_corpus.py` only.
- `corpus/document_requirements.yaml` — SME-owned matrix of which
  document kinds each review type requires.
- `design.md` — architectural source of truth. Update only when scope
  or conventions change, with a reason. Bump revision history at top.
- `src/letters/templates/*.md` — letter copy is SME-owned. Engineering
  edits the slot syntax; SMEs edit the prose.