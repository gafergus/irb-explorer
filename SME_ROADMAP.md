# IRB Explorer — Phases Ahead (v0.2 rebuild roadmap)

**Version 0.5.x — 2026-06-15.** Phases R3, R4, and R5 have all shipped:
Stage 2 jurisdictional gates, Stage 3 triage & classification, and the
Stage 4 § 46.111 review runner are built end-to-end. The SMEs' B1 (gate
prompts), B2/E1 (six letter templates), A2 (OHRP guidance scope), D1
(per-check "where to look" guidance), C2/C3 (triage drug/device +
Subpart D policy), A5 (2-tier severity), and G4 (retention = 3 years
post study closure) are all resolved and wired. Only Stage 5 (R6 —
determination + letter generator) and Stage 6 (R7 — post-approval)
remain; R6 is blocked on E2 (stipulation conventions). New open asks
since v0.4.2: D4 (advisory required-docs gap — confirm a missing
required document surfaces but does not block review completion), and
D1 Q4 (per-check false-positive guidance, prompt-iteration input).

**Version 0.4.2 — 2026-06-10.** R3 ask 4 (override workflow) gains a
note: the override-rationale capture should be the structured
reason-code drop-down proposed in `corpus/suggestion_catalog.yaml`,
pending the SME_ASKS.md B3 answer. See design.md §21
(cross-institutional signal, new in v0.5 of the design doc).

**Version 0.4.1 — 2026-05-25.** Partner IRB application form received
(NYSPI/NKI/OMH OneAegis xForm; see [SME_REVIEW.md §12](SME_REVIEW.md)).
This resolves the long-standing form-schema dependency. Phase R3 (field
extraction + jurisdictional gates) is **now unblocked on the schema
front**; remaining R3 blockers are SME sign-off on the gate prompts and
the new §12.2 matrix-validation asks.

**Version 0.4 — 2026-05-25.** Phase R8 has shipped most of its
sub-deliveries early — OIDC auth, admin panel, encrypted settings store,
retention sweeper, multi-provider LLM gateway, Docker image + GHA build —
alongside a new cross-cutting **adaptive institution branding** feature.
None of this changed Stage 2–6 product logic. See "v0.4 changes" section
below for the full list and the v0.4 SME asks. Prior: v0.3 (Study layer
+ 7-type triage + RNI), v0.2 (rebuild kickoff), v0.1 (Phases 1–3
foundation).

A companion to [SME_REVIEW.md](SME_REVIEW.md), written for Michael Rossano
and Melissa Scotti. This document covers what comes *after* the v0.2
rebuild kickoff (Phase R1) — the seven build phases (R2 through R8) that
turn the deterministic plumbing into an end-to-end analyst tool aligned
with the canonical 6-stage IRB workflow shown in `IMG_6081.png`.

The goal: make the SMEs' workload predictable. For each phase: what
exists at the end, what artifact the SMEs can review, and what we need
from the SMEs to unblock it.

## Status today (R1–R5 + most of R8 shipped; only R6 and R7 remain)

**613 tests passing.** Shipped to `main`:

- **R1** — Doc + scaffold realignment + MCP wiring + frontend skeleton
- **R2** — JSON API, Study layer, multi-doc intake, IntakePanel
- **R3** — Stage 2 jurisdictional gates, end-to-end. Three gates
  (A: research / B: human subjects / C: institution engaged) always
  run; cited evidence; analyst accept/override/needs-clarification
  decisions + short-circuit on a confirmed "No"; JurisdictionalPanel.
- **R4** — Stage 3 triage & classification, end-to-end. Single
  classification into the seven review types with cited rationale;
  analyst accept/modify decisions; TriagePanel. Retention re-anchored
  on study closure per G4.
- **R5** — Stage 4 § 46.111 review runner, end-to-end. Type-based
  routing (convened → the eight § 46.111 checks; exempt/expedited →
  the eligibility check; every type → the deterministic required-docs
  check); evidence-paired findings; analyst accept/modify/reject/
  needs-PI-clarification dispositions; ReviewPanel.
- **R8 (partial, early)** — OIDC auth + users + roles, admin panel
  (5 tabs), Fernet-encrypted settings store, retention sweeper with
  tombstones, multi-provider LLM gateway (anthropic_direct +
  anthropic_bedrock + anthropic_vertex + openai_direct + azure_openai),
  Dockerfile + GHA build-image workflow (multi-arch, cosign-signed
  on tag pushes, CPU-only torch). What remains in R8: Arq-based
  background tasks (today still FastAPI BackgroundTask), Postgres
  migration (today still SQLite), and the production hosting setup.
- **Adaptive institution branding (cross-cut, new in v0.4)** — setup
  wizard at `/admin/brand`, hybrid scrape + Claude vision extraction,
  WCAG-AA enforcement, versioned + rollback brand kits. See
  `SME_REVIEW.md` §11.1 for the governance questions.
- **v0.5 signal substrate (cross-cut, new in v0.5)** — content-free
  cross-institutional telemetry (`src/telemetry/`): SME-owned
  suggestion catalog, `signal.*` events riding the audit log,
  content-free invariant enforced structurally, consent-gated
  operator-pull export, Signal admin tab.

The 49-section 45 CFR 46 corpus + 3 OHRP guidance docs (A2-approved)
and the 16-check mapping are in place; the 7-review-type ×
12-document-kind matrix (`corpus/document_requirements.yaml`) is now
wired into the Stage 4 required-docs check.

Phase **R6** (Stage 5 determination + letters) is now the
highest-value next unlock — the six letter templates are SME-approved
(B2 + E1), so R6 is the letter `generator` + the `determinations` /
`letters` tables; it is blocked on **E2** (stipulation conventions).
Phase **R7** (post-approval) follows, where partner-specific event
taxonomy comes into play.

## How to read this document

Each phase below is described in three blocks:

- **What the system gains** — the new capability, in IRB-analyst language.
- **What the SMEs will see** — the artifact, screen, or output that
  lands at the end of the phase that the SMEs can review.
- **What we need from the SMEs** — explicit asks, in order of urgency.

Day estimates are engineering effort. Calendar weeks are realistic given
SME-review checkpoints between phases.

---

## Phase R2 — JSON API + Study-layer intake (~5 days, was ~3)

**v0.3 expansion:** Phase R2 grows by ~2 days to add the *Study* data
model and the multi-document intake workspace. The Study layer is the
new top-level entity; Submissions become its children. See
[SME_REVIEW.md §2.8 and §10](SME_REVIEW.md) and the v0.3 design spec.

### What the system gains

The existing parse + de-identify capability re-surfaced over a JSON API
that the new React frontend can consume. The Stage 1 Intake panel comes
to life — but at the *Study* level, not per-file:

- The dashboard lists **Studies**, not Submissions. Each row shows
  title, PI, draft/active status, document count, current stage.
- "New Study" form captures title, PI name, and optional short
  description.
- The Study workspace lets the analyst **attach multiple documents**
  to the draft study. The 12 v0.3 document kinds (Complete Application,
  Protocol, Consent, HIPAA Auth, IB/Drug Label, IFU/User Manual, 510(k)
  /PMA, IND/IDE Letter, Pharmacy Manual, Lab Manual, Survey,
  Recruitment Material — plus `other`) are selectable per document.
- Each document parses + de-identifies in the background as it's added;
  the analyst sees per-document progress (parse status, de-id status,
  span counts).
- **"Submit for review"** is the new Stage 1 → Stage 2 trigger.
  Draft Studies persist; analysts close the tab and come back via the
  dashboard.

### What the SMEs will see

The Study dashboard + Study workspace. The IntakePanel from the
original R2 plan now lives inside the Study workspace, scoped to the
draft Initial Submission.

### What we need from the SMEs

- **Walkthrough review of the Study workspace.** Sit with the SMEs,
  watch them create a study and attach the four or five documents that
  arrive with a typical submission, capture friction points.
- **Confirmation that the PHI summary surface is enough.** Does the
  analyst need a redaction-by-redaction inspector at this stage, or is
  the span count + status enough until Stage 4? *(Per SME Rossano,
  v0.2: PHI is rarely submitted with initial applications, so this is
  lower priority than originally scoped.)*
- **Confirmation of the 12 document kinds.** Are these the right
  intake-time labels, or should any be split / renamed? The kinds drive
  the §2.8 matrix lookup at Stage 4.

---

## Phase R3 — Stage 2 Jurisdictional Determinations (~4 days)

**✅ Shipped (PR #13, merged to `main`).** Stage 2 is built end-to-end:
the `jurisdictional_checks` table (migration 0012), all three gates
(A/B always run, C always runs) with corpus-injected regulation text,
analyst accept/override/needs-clarification decisions + short-circuit
on a confirmed "No", and the JurisdictionalPanel frontend. Unblocked by
**B1** (gate prompts approved — A/B at v1, C at v2) and **A2** (the
three OHRP guidance docs ingested under the approved v0.1 scope). The
three jurisdictional **letter** drafts are deferred to R6 with the rest
of letter drafting; the six templates are already SME-approved (B2 +
E1). The structured override-reason-code drop-down (B3) remains the
one open refinement. The historical phase description follows.

### What the system gains

Three sequential gates running automatically after intake:

- **Gate A — Is it research?** (45 CFR 46.102(l))
- **Gate B — Human subjects?** (45 CFR 46.102(e))
- **Gate C — Institution engaged?** (OHRP "Engagement of Institutions"
  guidance)

Each gate produces a finding with cited evidence. Any "No" short-circuits
the rest of the workflow and drafts a determination letter from a
template (Not Research / NHSR / Not Engaged). Letters are **drafts only**
— the analyst confirms before any letter is exported.

The flexible-flow model takes effect: stages 3, 4, 6 are auto-marked
`not_applicable` when a gate returns "No". The analyst can override any
short-circuit; overrides are audit-logged.

### What the SMEs will see

The **JurisdictionalPanel** with three gate cards side-by-side. Each
shows: the gate question, the LLM finding, the cited evidence excerpt
from the protocol, and *Accept* / *Override* controls. The
`StageStepper` at the top of the page renders skipped stages
struck-through; clicking one opens a "why was this skipped?" dialog.

Three draft letter templates the SMEs review for tone, content, and
regulatory citations.

### What we need from the SMEs ✅ resolved (R3 shipped)

The asks below are kept for the record; all are resolved except B3
(override reason codes), which is a refinement, not a blocker.

1. **Validate the gate prompts.** ✅ Resolved via B1 — prompts A/B
   shipped at v1, C at v2. The exact wording the LLM is asked
   determines its accuracy. We draft the prompts; SMEs confirm.
   Specifically:
   - Gate A: what borderline cases (program evaluation, QI projects,
     case reports) should be called *not research*?
   - Gate B: what about sensitive secondary-data uses?
   - Gate C: institution-engagement edge cases (consortium roles,
     subcontracted analyses, central IRBs).
2. **Three letter templates** — Not Research, NHSR, Not Engaged. ✅
   Approved (part of the six templates under B2 + E1); the drafts
   themselves are generated in R6. Letterhead, salutation, citations,
   sign-off conventions.
3. **OHRP guidance scope** for Gate C — ✅ resolved via A2 (the three
   OHRP guidance docs are ingested). Which version of the engagement
   guidance is canonical for the institution? (This is the long-running
   §1.5 question from SME_REVIEW.md, now bound to a specific blocker.)
4. **Override workflow.** ⏳ B3 open (refinement, not a blocker — the
   override path itself shipped). Confirm that "analyst overrides a short-circuit
   to send to full-board for second opinion" is the right escape hatch.
   *(v0.4.2 note: the override-rationale capture should be the
   structured drop-down — the five reason codes proposed in
   `corpus/suggestion_catalog.yaml` — pending the SME_ASKS.md B3 Q3
   answer. The content-free signal subsystem (design.md §21) requires
   the structured form: enum codes can leave the instance in aggregate;
   free text never can. A free-text note can still exist locally
   alongside the code.)*

---

## Phase R4 — Stage 3 Triage & Classification (~4 days, was ~3)

**v0.3 expansion:** Triage now resolves to one of **seven** review
types (was three). See [SME_REVIEW.md §2.8](SME_REVIEW.md). The extra
day covers prompt work for drug/device sub-pathway detection.

**✅ Shipped (PR #14, merged to `main`).** Stage 3 is built end-to-end:
the `triage_classifications` table + `studies.closed_at` (migration
0013), the `triage_classifier` prompt at v1 (C2/C3 drug-device +
Subpart D policy encoded), corpus-injected §46.104/§46.110/subpart
text, analyst accept/modify decisions (confirmed triage is immutable),
and the TriagePanel frontend. The document-requirements gap evaluation
moved into product code. Retention was re-anchored on **study closure**
per **G4** ("retain 3 years after the study closes"), via
`POST /api/studies/{id}/close`. The historical phase description
follows.

### What the system gains

Automatic classification of submissions that pass jurisdictional gates
into one of the seven v0.3 review types: `exempt`, `expedited_other`,
`expedited_drug`, `expedited_device`, `convened_other`, `convened_drug`,
`convened_device`. Citations attached:

- **Exempt** — 46.104 category.
- **Expedited** — 46.110 category plus drug/device sub-classification
  (drug: protocol references an investigational drug + IND or
  IND-exempt determination; device: investigational device + 510(k)/
  PMA/IDE evidence).
- **Convened** — pathway by exclusion (not exempt, not expedited),
  with drug/device sub-classification when applicable.

Subpart B / C / D applicability flags fire in parallel.

### What the SMEs will see

The **TriagePanel** — the second human-in-the-loop gate. The
classification result includes pathway + subtype, the cited rationale
(excerpt + 46.104 or 46.110 category + the drug/device evidence
excerpt), and *Accept* / *Override* / *Reclassify* controls. The seven
type slots are surfaced as a radio group; Subpart flags appear as
side-panel callouts.

### What we need from the SMEs ✅ resolved (R4 shipped)

The drug/device + Subpart D policy asks below were resolved by **C2/C3**
(SME-resolved 2026-06-08) and encoded in the triage classifier prompt.
The validation-case set is still useful as ongoing accuracy input.

1. **Validation cases** — at least one of each review type:
   - 1 Exempt
   - 1 Expedited Other (chart review)
   - 1 Expedited Drug
   - 1 Expedited Device
   - 1 Convened Other
   - 1 Convened Drug
   - 1 Convened Device
   - 1 Subpart B trigger
   - 1 Subpart D trigger
   These can come from the paired-submissions fixture set being
   assembled with the SMEs.
2. **Hard-call cases** the SMEs remember. Submissions that took
   committee debate to triage tell us where the classifier should err
   on the side of escalating to human review.
3. **Drug/device boundary cases.** Combination products, IND-exempt
   trials, off-label use of FDA-cleared devices, software-as-a-medical-
   device — how does the institution want these classified?
4. **Subpart D age threshold** — institution policy on how the system
   should classify "ages 17–18" or pediatric subgroups in adult studies.

---

## Phase R5 — Stage 4 Review (~7 days, was ~6)

**v0.3 expansion:** Stage 4 now consumes
[`corpus/document_requirements.yaml`](corpus/document_requirements.yaml)
— the SME-owned matrix mapping each of the 7 review types to its
required (`Y`), conditional (`M`), and not-applicable (`N`) document
kinds. The extra day covers the missing-document check + the seven
distinct expected-document sets surfaced in the UI.

**✅ Shipped (PR #15).** Stage 4 is built end-to-end: the `review_checks`
+ `findings` tables (migration 0014), ten check prompt modules (the
eight § 46.111 checks + `exempt_eligibility` + `expedited_eligibility`)
built from the **D1**-approved "where to look" guidance
(Rossano/Scotti 2026-06-08), type-based routing (convened → the eight
.111 checks; exempt/expedited → the eligibility check; every type → the
deterministic required-docs check), evidence-paired findings with
analyst accept/modify/reject/needs-PI-clarification dispositions,
completion-requires-all-expected-checks, and the ReviewPanel frontend.
Severity follows the **A5** 2-tier (major / minor) rubric. Two open
asks track here as prompt-iteration / sign-off input, not blockers:
**D1 Q4** (per-check known false positives) and **D4** (advisory
required-docs gap — confirm that a missing required document *surfaces*
but does not *block* review completion, which is how it shipped). The
historical phase description follows.

### What the system gains

For convened submissions, the system walks **45 CFR 46.111(a)(1)–(7)
plus (b)** as discrete checks. Each check produces a finding with
severity, source-document evidence excerpt, and citation back to the
regulatory section. For exempt and expedited submissions, the
appropriate alternative pathway runs (limited IRB review where
applicable; minimal-risk + category eligibility verification).

**New in v0.3:** A *required-documents check* fires first for every
review type. Stage 4 reads the YAML matrix for the assigned review
type and surfaces a finding for each missing `Y` document (severity
major) and a note for each missing `M` document (severity minor /
advisory). The required-documents check has no LLM call — it's pure
data lookup against the document set attached to the Study. *(As
shipped, this check is **advisory**: a missing required document
surfaces but does not block review completion — see open ask D4.)*

The hard validation from v0.1 stays: a finding without paired
evidence + citation triggers a strict-prompt retry; after two failures
the finding is marked *needs human review* and surfaced to the analyst
explicitly.

### What the SMEs will see

The **ReviewPanel** — this is the screen analysts will spend the most
time in. Source document on the left (with hover-highlighting of
evidence excerpts), findings on the right (with state machine controls:
*Accept* / *Modify* / *Reject* / *Needs PI clarification*). For
full-board submissions, the eight § 46.111 sub-criteria are surfaced as
a checklist running down the panel.

### What we need from the SMEs ✅ mostly resolved (R5 shipped)

This phase is where SME input most directly shapes system behavior.
Items 1–3 are resolved (D1, A5, matrix wired). Item 4 (D1 Q4) and the
new D4 advisory-gap confirmation remain as prompt-iteration / sign-off
input; item 5 (D3 / FDA scope) is still deferred.

1. **Sign-off on the language used for each check.** ✅ Resolved via
   **D1** — the per-check "where to look" guidance shipped as the v1
   check prompts. We draft the
   prompts; the SMEs validate that the system asks the right *question*
   for each criterion. For example: "Are risks minimized?" is the
   criterion; what specific things does the SME look for in a protocol
   that answers that?
2. **Severity rubric.** ✅ Resolved via **A5** — the 2-tier (major /
   minor) rubric is wired into the check prompts. When is a finding
   *major* (PI must respond
   before approval) vs. *minor* (note for the convened meeting)?
   *Per SME (Rossano, v0.2): severity should map back to the .111
   approval criteria — if the item fails approval criteria, it's
   major; minor changes that do not affect the criteria move forward
   to the convened meeting. The "informational only" tier originally
   proposed is dropped pending an SME example.*
3. **Document requirements matrix sign-off.** ✅ Matrix is wired into
   the Stage 4 required-docs check. The
   [`corpus/document_requirements.yaml`](corpus/document_requirements.yaml)
   shipped in v0.3 is the SME's spreadsheet encoded as data. Review
   each of the 7 × 12 = 84 cells for accuracy. Especially the `M`
   (conditional) entries — what trigger makes them required?
4. **Per-check known false positives.** ⏳ **D1 Q4 OPEN** — tracked as
   prompt-iteration input, not a build blocker. The SMEs have intuition
   about where the criteria *look* like they're failing but in fact
   aren't. We capture these as guardrails in the prompts.
5. **Advisory required-docs gap** (NEW — **D4 OPEN**). As shipped, a
   missing *required* (`Y`) document surfaces a finding but does **not**
   block review completion. Confirm this advisory-not-blocking posture
   is correct, or specify which document kinds (if any) should hard-gate
   completion.
6. **FDA guidance scope decision** (**D3** — see SME_REVIEW §5 item 11).
   ⏳ Still deferred. Do drug/device review types (IND/IDE/510(k)/PMA
   citations) pull in 21 CFR 50/56/312/812, or stay deferred?

---

## Phase R6 — Stage 5 Determination + Revisions (~4 days)

**▶ Next up — blocked on E2.** With R3–R5 shipped, R6 is the
highest-value remaining unlock. The six letter templates are already
SME-approved (**B2 + E1**), so the R6 build is the letter `generator`
plus the `determinations` and `letters` tables — the templates feed it,
they are not the open work. R6 lacks only **E2** (stipulation
conventions) before it can ship.

### What the system gains

The state machine over outcomes: **Approved** / **Contingent (with PI
revision-stipulation loop)** / **Deferred** / **Disapproved**. Plus
direct routing from Stage 2 short-circuits (`not_research`, `nhsr`,
`not_engaged`).

Letter generation: each outcome drafts the appropriate letter from a
Markdown template, populated with deterministic citations from the
pinned corpus and LLM-smoothed prose (the citations are never
LLM-generated).

For Contingent: the stipulations editor lets the analyst capture each
stipulation with its regulatory citation. The PI revision intake re-opens
the workspace; the analyst marks each stipulation *adequate* /
*inadequate*; outcome flips to *Approved* once all are adequate.

### What the SMEs will see

The **DeterminationPanel**. Outcome dropdown; for Contingent, a
StipulationEditor (each stipulation is a numbered row with citation +
text); a live LetterPreview rendering the draft as the analyst edits.

### What we need from the SMEs

1. **Letter template review.** ✅ Resolved via **B2 + E1** — the six
   templates (three jurisdictional + three determination: Approved,
   Contingent, Deferred / Disapproved) are SME-approved; R6 wires them
   into the generator. Letterhead, salutation, regulatory citations,
   stipulation listing format, signature block.
2. **Stipulation language conventions.** ⏳ **E2 OPEN — the R6 blocker.**
   What does a typical stipulation look like — its tone, its
   specificity, whether it carries a deadline?
3. **PI revision workflow.** When the PI submits revisions, what does
   that intake actually look like — an email, a portal upload, a smart-
   form revision? This shapes what `POST /api/revisions` accepts.

---

## Phase R7 — Stage 6 Post-Approval Oversight (~4 days)

**v0.3 terminology update:** "Adverse Event" → "Reportable New
Information (RNI)." Per SME (Rossano, v0.2 comments 43 + 62), RNI is
the Huron-aligned umbrella term covering unanticipated problems,
noncompliance events, and serious adverse events. The standalone
"Adverse Event" event kind narrowed scope too far.

### What the system gains

Three event types, each as a child Submission under the parent **Study**
(the new v0.3 top-level entity):

- **Continuing Review** — periodic re-approval. Records the corpus
  version pinned at original approval (`approved_against_corpus_version`)
  so the analyst always knows which regulatory snapshot the original
  approval was made under.
- **Amendment** — change to an approved protocol. Re-runs only the
  affected check(s) — e.g. a consent-form amendment re-runs
  `informed_consent` + `documentation_of_consent`. Amendments may add
  or replace documents on the Study; the analyst tags new documents
  with their kind, same as initial intake.
- **Reportable New Information (RNI)** — analyst-driven intake covering
  unanticipated problems, noncompliance events, and serious adverse
  events. The system classifies the RNI subtype + severity and
  surfaces the corresponding reporting checklist.

### What the SMEs will see

The **PostApprovalPanel** — a timeline view of the parent Study with
each event as a row. Per-event drill-down opens a focused workspace.
Document attachments per event reuse the same 12-kind taxonomy from
Stage 1.

### What we need from the SMEs

1. **RNI subtype taxonomy.** The umbrella term is settled; the
   subtypes the analyst chooses (unanticipated problem / noncompliance
   / serious adverse event / other) need SME sign-off — including the
   reporting-checklist content per subtype.
2. **Continuing review lookback.** What's surfaced in the CR view —
   findings since last approval, RNI summary, enrollment numbers? What
   would the analyst expect to see first?
3. **Amendment scope detection.** How does the system decide which
   Stage 4 checks to re-run when an amendment lands? SME guidance on
   common amendment types (consent-only, protocol-design, personnel,
   recruitment) → check sets.

---

## Phase R8 — Hardening + Auth + Deploy (~4 days)

### What the system gains

The plumbing that makes it production-ready, not a developer machine:

- SQLite → Postgres
- Local disk → S3-compatible object storage with encryption at rest
- FastAPI BackgroundTasks → Arq job queue with retry semantics
- Session auth (FastAPI Users) replacing the dev `X-Analyst-User` header
- Audit log surfaced in the UI
- Deployment to the chosen hosting environment

### What the SMEs will see

Mostly invisible — but the things that *do* affect the SMEs land here:
auth, hosting environment, and the data-flow path the privacy office
has to bless.

### What we need from the SMEs

1. **Hosting decision** (design.md §10 Q5). Cloud, on-prem, or hybrid?
   Affects auth, storage, and the LLM provider's BAA path.
2. **Privacy office sign-off on the de-id data flow** (design.md §10
   Q4). Raised in [SME_REVIEW.md §4](SME_REVIEW.md). If the office
   rules out the LLM verification step, we ship Presidio-only — single
   setting flip with no schema changes.

---

## Timeline summary (rebuild phases)

| Phase | What lands | Build days | Calendar estimate | Status |
|-------|------------|-----------:|-------------------|--------|
| R1 | Doc + scaffold + MCP wiring | 3 | ~3 days | ✅ shipped |
| R2 | JSON API + Study layer + multi-doc intake | 5 | 1–1.5 weeks | ✅ shipped |
| R3 | Jurisdictional gates + short-circuit | 4 | 1 week | ✅ shipped |
| R4 | Triage (7 review types) + second HITL gate | 4 | ~4 days | ✅ shipped |
| R5 | § 46.111 review runner + required-docs check | 7 | 1.5–2 weeks | ✅ shipped |
| R6 | Determination + revisions | 4 | 1 week | ▶ next — blocked on E2 |
| R7 | Post-approval oversight (CR / Amendment / RNI) | 4 | 1 week | planned |
| **R8 (partial)** | Auth + admin + settings + retention + multi-provider LLM + Docker/CI | 4→7 | 1.5 weeks | ✅ mostly shipped |
| **Branding (cross-cut, v0.4)** | URL-driven institution skin wizard | +2 | parallel | ✅ shipped |
| **Total** | **End-to-end shippable system** | **40** | **~8–11 weeks** |

*v0.3 added 4 build-days (R2 +2, R4 +1, R5 +1). v0.4 added 5 build-days
in R8 expansion + the cross-cutting branding work; offset because the
R8 work landed early in parallel with R2.*

The calendar estimate is conservative because each phase has SME review
checkpoints; build days measure engineering effort only.

## Dependencies that shape the timeline

| Dependency | Owner | Phase blocked | Status |
|------------|-------|---------------|--------|
| Partner's IRB application form | Institutional partner | R3+ | ✅ RESOLVED (OneAegis xForm, 2026-05-25) |
| eIRB export format | Institutional partner | R2 | OPEN |
| 5–10 paired submissions with ground truth | SMEs + engineering | R5 | OPEN (ongoing accuracy input; R5 shipped) |
| Per-check prompt language sign-off | SMEs | R3, R5 | ✅ RESOLVED (B1 gates + D1 checks) |
| Severity rubric (major / minor) | SMEs | R5 | ✅ RESOLVED (A5, 2-tier) |
| Letter templates (3 jurisdictional + 3 outcome) | IRB office + SMEs | R3, R6 | ✅ RESOLVED (B2 + E1) |
| Stipulation language conventions | SMEs | R6 | OPEN (E2 — the R6 blocker) |
| Sample of current first-pass review document | IRB office | R6 | OPEN |
| Post-approval event taxonomy | SMEs | R7 | OPEN |
| Hosting environment | Institution | R8 | OPEN |
| Privacy office sign-off on de-id path | Privacy office | R8 | OPEN |
| OHRP guidance scope (engagement) | SMEs | R3 (Gate C) | ✅ RESOLVED (A2 — 3 guidance docs) |
| Refresh cadence for the eCFR MCP | SMEs | R1 / ongoing | OPEN |
| Document requirements matrix accuracy | SMEs | R5 | OPEN — matrix wired into Stage 4 check; cell validation pending |
| Seven-type review taxonomy coverage | SMEs | R4 | OPEN (validation cases ongoing; R4 shipped) |
| Drug/device boundary cases for triage | SMEs | R4 | ✅ RESOLVED (C2/C3, 2026-06-08) |
| RNI subtype taxonomy + reporting checklists | SMEs | R7 | OPEN (NEW in v0.3) |
| Per-check false positives | SMEs | R5 | OPEN (D1 Q4 — prompt-iteration input) |
| Advisory required-docs gap | SMEs | R5 | OPEN (D4 — NEW; confirm surface-not-block) |
| FDA guidance scope decision | SMEs | R5 | OPEN (D3) |
| **Branding extraction policy** (vision LLM on public website) | SMEs + Privacy | cross-cut | OPEN (NEW in v0.4) — see SME_REVIEW.md §11.1 |
| **OIDC IdP + claim mapping** | IT / SMEs | R8 | OPEN (NEW in v0.4) — see SME_REVIEW.md §11.2 |
| **Admin-role provisioning model** | SMEs + IT | R8 | OPEN (NEW in v0.4) — see SME_REVIEW.md §11.2 |
| **Per-document-kind retention windows** | Records Mgmt + SMEs | R8 | OPEN (NEW in v0.4) — see SME_REVIEW.md §11.4 |
| **BAA-eligible LLM provider acceptance** | Privacy | R8 | OPEN (NEW in v0.4) — see SME_REVIEW.md §11.5 |
| **Encrypted settings key custody + escrow** | IT Security | R8 | OPEN (NEW in v0.4) — see SME_REVIEW.md §11.6 |

With prompt language (B1, D1) and letter templates (B2, E1) all
resolved and the partner's application form in hand, the rate-limiting
dependency for the *advisory* parts of the system is now **E2
(stipulation conventions)** — the single SME-owned blocker for R6
(Stage 5). After R6, R7 (post-approval) gates on the RNI subtype
taxonomy + reporting checklists.

## What is *not* in scope (lifted from design.md §13)

- 21 CFR Parts 50, 56, 312, 812 (FDA / IND-IDE) — out until the
  human-subjects path is shipped.
- Multi-IRB reliance, conflict of interest, CITI verification.
- PI self-check UI.
- Multi-institution or multi-IRB tenancy.
- A chat interface, an agentic workflow, or vector retrieval over the
  regulatory corpus.
- **Autonomous letter issuance.** All letters are drafts; analyst
  confirms before issuance.
- **Runtime LLM access to MCP tools.** The eCFR MCP is used at
  corpus-refresh time only.

---

## v0.4 changes (summary)

For SME orientation, the v0.4 deltas to this roadmap:

1. **Most of R8 shipped early in parallel with R2** — OIDC auth, users
   table + roles, admin panel (5 tabs), Fernet-encrypted settings
   store, retention sweeper, multi-provider LLM gateway (5 variants),
   Dockerfile + multi-arch GHA build workflow with cosign-on-tag
   signing.
2. **New cross-cutting feature: adaptive institution branding.** A
   four-step wizard at `/admin/brand` extracts a complete institution
   skin from a single URL (Playwright + DOM scraper + Claude vision +
   WCAG-AA), versions it, and applies it to the entire UI via CSS
   variables. See `SME_REVIEW.md` §11.1.
3. **No product-logic changes in Stages 2–6.** The 16 review checks,
   the 6-stage workflow, the letter templates, and the hard
   constraints from `SME_REVIEW.md` §3 carry over unchanged. v0.4 is
   operational plumbing, not regulatory scope.
4. **What's left for R8:** Arq-based background tasks (still
   FastAPI BackgroundTask today), Postgres migration (still SQLite
   today), production hosting setup, observability/metrics.

## v0.3 changes (summary)

For SME orientation, the v0.3 deltas to this roadmap:

1. **R2 grew from ~3 to ~5 days** — the Study layer and multi-document
   intake workspace land here.
2. **R4 grew from ~3 to ~4 days** — triage classifier now resolves to
   one of seven review types (was three), with drug/device sub-pathway
   detection.
3. **R5 grew from ~6 to ~7 days** — a required-documents check using
   the new `corpus/document_requirements.yaml` matrix runs ahead of
   the §46.111 checklist for every review type.
4. **R7 terminology** — "Adverse Event" → "RNI" per SME Rossano. Event
   model and post-approval UI use RNI throughout.
5. **No phases added or removed.** The 6-stage workflow shape is
   unchanged.

## Asks at the foundation (R3–R5 now resolved)

These are the asks from [SME_REVIEW.md §5](SME_REVIEW.md), restated
here so the roadmap is self-contained. As of v0.5.x, the asks that
gated R3–R5 (items 1, 2, 6, 8–10's R5 framing) are resolved and wired;
they are kept below for the record.

1. Validate the 16 review checks and their citations.
2. Decide which OHRP guidance documents enter scope (specifically blocks
   Gate C in R3).
3. Confirm whether the LLM-verification de-id path is acceptable to the
   privacy office *(deprioritized v0.3 per SME guidance: PHI rarely
   submitted with initial applications)*.
4. Flag any vocabulary terms to enforce or ban beyond the v0.3 list
   (*exempt / expedited / convened / minimal risk / greater than
   minimal risk / "more than a minor increment over minimal risk" /
   the seven review-type identifiers / RNI*).
5. Letter templates — six drafts (3 jurisdictional + 3 determination).
6. Severity rubric *(SME guidance v0.2: map to .111 criteria; major
   if criteria fail, minor otherwise; "informational" tier dropped)*.
7. Post-approval event taxonomy *(resolved v0.3: CR / Amendment /
   RNI)*. RNI subtypes still need SME sign-off (see R7).
8. **Document requirements matrix** (NEW v0.3) — validate
   `corpus/document_requirements.yaml` cell-by-cell.
9. **Seven-type review taxonomy** (NEW v0.3) — confirm the 7 slots are
   the right shape, or propose further splits.
10. **FDA guidance scope** (NEW v0.3) — in or out for R5?
11. **Branding extraction policy** (NEW v0.4) — vision-LLM-on-public-
    institution-website acceptable? Strict-AA refusal the right
    default? See `SME_REVIEW.md` §11.1.
12. **OIDC IdP + admin-role provisioning** (NEW v0.4) — which IdP, how
    are admins designated? See `SME_REVIEW.md` §11.2.
13. **Retention windows per document kind** (NEW v0.4) — needs
    Records-Management input. See `SME_REVIEW.md` §11.4.
14. **BAA-eligible LLM providers** (NEW v0.4) — which of the 5 variants
    are acceptable under the institution's BAA, and should
    non-BAA-eligible variants be disabled in production? See
    `SME_REVIEW.md` §11.5.
15. **Encrypted settings key custody** (NEW v0.4) — who holds the
    Fernet key, how is it rotated, is there an escrow? See
    `SME_REVIEW.md` §11.6.

Items 1–2 unblocked R3 (✅ resolved — B1, A2). Items 4, 6, 8–9
unblocked R4–R5 (✅ resolved — C2/C3, A5, D1; matrix wired). Item 5
(letter templates ✅ B2 + E1) plus the still-open **E2** (stipulation
conventions) and **D1 Q4** / **D4** govern R6 and R5 prompt-iteration;
item 7 (RNI subtypes) gates R7. Item 10 (D3 / FDA scope) may still pull
additional regulatory scope into R5.
**Items 11–15 are required before the pilot regardless of phase** —
they govern the operational plumbing already in production code.
