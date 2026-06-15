# IRB Explorer — SME Review Packet

**Version 0.5.x — 2026-06-15.** Stages 2–4 are now built end-to-end
(Phases R3, R4, R5). The SME validations this packet requested are largely
resolved and wired into code: the three jurisdictional gate prompts (B1)
and six letter templates (B2/E1) are approved; OHRP guidance scope (A2) is
resolved with three guidance documents ingested into the corpus; the
per-check "46.111 where to look" guidance (D1) is encoded into ten Stage-4
check prompts; the drug/device + Subpart D triage policy (C2/C3), the
2-tier severity rubric (A5), and the retention anchor (G4 — three years
after study closure) are all wired. Remaining SME items: E2 (stipulation
conventions — blocks the R6 determination letters), B3 (structured
override/finding reason codes), D3 (whether FDA 21 CFR citations enter the
drug/device checks), D4 (new — confirm a missing required document is
advisory at Stage 4 and does not block review completion), the
per-document-kind retention windows (G4 sub-questions), G7 (signal
consent-clause wording), and D1 Q4 (per-check false-positive guidance).

**Version 0.4.1 — 2026-05-25.** Partner IRB application form received from
the SME. The NYSPI/NKI/OMH IRB Protocol Form (exported from the **OneAegis**
enterprise platform; 42 pages, 93 sections) is the canonical schema for
Phase R3+ field extraction. This resolves §8 deps #1 (partner form) and #2
(eIRB export format). See new **§12** for what the form tells us and the
concrete matrix-validation asks it raises.

**Version 0.4 — 2026-05-25.** Adds five operational-governance topics that
landed alongside the recent build: adaptive institution branding (URL-driven
skin), OIDC auth + user roles, an admin panel for runtime settings, a
retention sweeper with audit tombstones, and a multi-provider LLM gateway.
These are early-shipped pieces of what was originally Phase R8, plus a
cross-cutting branding feature. See **§11** for the full v0.4 governance
topics and what we need the SMEs to validate. The substantive product
content (§1–§10) is unchanged from v0.3.

Prior version history: v0.3 (Study layer + 7-type triage + RNI),
v0.2 (Stage rebuild), v0.1 (Phases 1–3 foundation).

This document is for Michael Rossano and Melissa Scotti who will validate
the foundational behavior of the IRB Explorer pre-review system before the
pilot work begins. **Stages 1–4 are now built end-to-end** (Phases R1–R5;
see [design.md](design.md) §11). The validations this packet requested are
largely complete and wired into code: Stage 2 jurisdictional gates (R3),
Stage 3 triage (R4), and the Stage 4 §46.111 review-check runner (R5) all
ship under SME-approved prompts and policy. The remaining gate is **E2
(stipulation conventions)**, which blocks the Stage 5 determination letters
in R6; the rest of the open items below are refinements, not build
blockers.

## What this system is and is not

**It is** a deterministic pipeline that performs the *mechanical first pass*
of an IRB review: parse, de-identify, classify, walk the regulatory criteria,
present findings.

**It is not** a determinative system. Every finding is advisory, every
classification is gated by an analyst confirmation, and every cited regulation
must trace back to real text in a pinned corpus. These constraints are
enforced in code (see [§3 below](#3-hard-constraints-enforced-in-code)).

## 1. Regulatory scope and authoritative sources

### 1.1 The Common Rule — 45 CFR 46

The system is anchored in **45 CFR Part 46 — Protection of Human Subjects**, the
HHS regulation implementing the Common Rule. The corpus snapshot is pinned to
the **2024-01-01 eCFR revision** of Part 46.

- **Source:** Code of Federal Regulations, Title 45, Subtitle A, Subchapter A,
  Part 46. eCFR: <https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-A/part-46>
- **API:** <https://www.ecfr.gov/api/versioner/v1/full/2024-01-01/title-45.xml?part=46>
- **Local copy:** `corpus/cfr_45_46/` (49 section files, frontmatter-keyed by
  section ID; see `corpus/VERSION` for the corpus semver).

The system covers **Subparts A through E**:

| Subpart | Scope | Section files |
|---------|-------|---------------|
| A | Basic HHS Policy for Protection of Human Research Subjects | `46.101` – `46.124` |
| B | Pregnant Women, Human Fetuses and Neonates | `46.201` – `46.207` |
| C | Prisoners | `46.301` – `46.306` |
| D | Children | `46.401` – `46.409` |
| E | Registration of IRBs | `46.501` – `46.505` |

For MVP, **Subparts B/C/D contribute applicability detection only** — their
deeper checklists are deferred to v2 (design.md §3.2, §5.8).

### 1.2 Sections most heavily used by the checks

These are the regulatory anchors the runtime checks reference. The full text
of each lives in `corpus/cfr_45_46/<section>.md`.

- **45 CFR 46.104** — Exempt research categories. Used by `exempt_eligibility`.
- **45 CFR 46.110** — Expedited review procedures. Used by `expedited_eligibility`.
- **45 CFR 46.111** — Criteria for IRB approval of research. Anchors **8 of 16** mapped checks (risks minimized; risk/benefit; equitable selection; informed consent; documentation of consent; data monitoring; privacy/confidentiality; vulnerable populations).
- **45 CFR 46.116** — General requirements for informed consent.
- **45 CFR 46.117** — Documentation of informed consent.

### 1.3 PHI policy — HIPAA Safe Harbor

The de-identification pipeline targets the **18 identifiers** enumerated in
HIPAA's Safe Harbor method.

- **Source:** 45 CFR 164.514(b)(2) — Safe Harbor de-identification.
- **eCFR:** <https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-E/section-164.514>
- **OCR Guidance:** *Guidance Regarding Methods for De-identification of
  Protected Health Information in Accordance with the Health Insurance
  Portability and Accountability Act (HIPAA) Privacy Rule* —
  <https://www.hhs.gov/hipaa/for-professionals/privacy/special-topics/de-identification/index.html>

### 1.4 Foundational ethics references (informational; not part of the corpus)

These are not parsed into the corpus — they sit upstream of the regulation —
but they shape the vocabulary discipline the system enforces.

- *The Belmont Report* (1979) — National Commission for the Protection of
  Human Subjects of Biomedical and Behavioral Research.
  <https://www.hhs.gov/ohrp/regulations-and-policy/belmont-report/index.html>
- The Office for Human Research Protections (OHRP):
  <https://www.hhs.gov/ohrp/>

### 1.5 OHRP guidance — pending SME selection

**RESOLVED 2026-06-10 (A2):** the SMEs selected the v0.1 OHRP guidance
scope and three documents are now ingested into `corpus/ohrp_guidance/`
(engagement of institutions, informed-consent FAQ, vulnerable-populations
FAQ). The Stage 2 engagement gate (Gate C) cites the engagement guidance
directly. The candidate list below is retained for the record; the
vulnerable-populations open question (Rossano, v0.2) is resolved by the
ingested FAQ. Candidates as originally proposed:

- **Engagement of Institutions in Human Subjects Research** —
  <https://www.hhs.gov/ohrp/regulations-and-policy/guidance/guidance-on-engagement-of-institutions/index.html>
- **Informed Consent FAQs** —
  <https://www.hhs.gov/ohrp/regulations-and-policy/guidance/faq/informed-consent/index.html>
- **Vulnerable Populations** (Subpart B/C/D-specific FAQs) — *SME open
  question (Rossano, v0.2 review): does this refer to the OHRP FAQ page
  at <https://www.hhs.gov/ohrp/regulations-and-policy/guidance/faq/>, or a
  specific subpart-D FAQ document?*

> **SME correction (Rossano, v0.2):** *Expedited Review Categories* (1998
> + updates) was previously listed here. Per the SME, this is not OHRP
> guidance — it represents the actual regulatory categories. The 46.110
> categories list now travels with the pinned 45 CFR 46 corpus rather
> than `corpus/ohrp_guidance/`. The citation in `check_to_section.yaml`
> resolves under `corpus/cfr_45_46/`.

Any guidance accepted into scope lands as a markdown file with the same
frontmatter shape as the CFR sections, and citations to it can then appear in
`corpus/check_to_section.yaml` without code changes.

## 2. The 16 review checks (current `check_to_section.yaml`)

Every check is mapped to one or more regulatory sections by hand. The mapping
is the actual product knowledge — it is not generated by the LLM, not learned,
and not retrieved by similarity. See
[corpus/check_to_section.yaml](corpus/check_to_section.yaml) and design.md §5.4.

### 2.1 § 46.111 approval criteria (Subpart A — convened review)

| Check ID | Citations |
|----------|-----------|
| `risks_minimized` | 45 CFR 46.111(a)(1), (a)(2) |
| `risks_reasonable_to_benefits` | 45 CFR 46.111(a)(2) |
| `equitable_selection` | 45 CFR 46.111(a)(3) |
| `informed_consent` | 45 CFR 46.111(a)(4), 46.116 |
| `documentation_of_consent` | 45 CFR 46.111(a)(5), 46.117 |
| `data_monitoring` | 45 CFR 46.111(a)(6) |
| `privacy_confidentiality` | 45 CFR 46.111(a)(7) |
| `vulnerable_populations_protections` | 45 CFR 46.111(b) |

### 2.2 Pathway eligibility

| Check ID | Citations |
|----------|-----------|
| `exempt_eligibility` | 45 CFR 46.104 |
| `expedited_eligibility` | 45 CFR 46.110 |

### 2.3 Subpart applicability flags

| Check ID | Citations |
|----------|-----------|
| `subpart_b_applicability` | 45 CFR 46.201, 46.204 |
| `subpart_c_applicability` | 45 CFR 46.301, 46.305 |
| `subpart_d_applicability` | 45 CFR 46.401, 46.404, 46.405, 46.406, 46.407 |

### 2.4 Jurisdictional gates (NEW in v0.2 rebuild — Stage 2)

These three gates run sequentially before triage. Any "No" short-circuits
downstream stages and drafts a determination letter (analyst confirms
before issuance).

| Check ID | Citations | Letter drafted on "No" |
|----------|-----------|------------------------|
| `is_research` | 45 CFR 46.102(l) | "Not Research" |
| `human_subjects` | 45 CFR 46.102(e) | NHSR (Not Human Subjects Research) |
| `institution_engaged` | OHRP "Engagement of Institutions" guidance | "Not Engaged" |

The third gate's citation now resolves against the engagement guidance
ingested into `corpus/ohrp_guidance/` (A2 resolved 2026-06-10; see §1.5).
All three gates ship in the Stage 2 runner (R3): prompts A/B at v1 under
B1 approval, Gate C at v2.

### 2.5 Determination outcomes (NEW in v0.2 rebuild — Stage 5)

Each determination outcome must record evidence + cited rationale, even
though the outcome itself is the analyst's call:

| Outcome | Citation anchor for letter | Notes |
|---------|---------------------------|-------|
| `approved` | 45 CFR 46.111 (criteria satisfied) | Standard approval letter |
| `contingent` | 45 CFR 46.111 (specific stipulations) | PI revision-stipulation loop |
| `deferred` | 45 CFR 46.111 (criteria not yet satisfiable) | Returned to PI |
| `disapproved` | 45 CFR 46.111 (criteria cannot be satisfied) | Returned to PI |
| `not_research` | 45 CFR 46.102(l) | From Stage 2 short-circuit |
| `nhsr` | 45 CFR 46.102(e) | From Stage 2 short-circuit |
| `not_engaged` | OHRP engagement guidance | From Stage 2 short-circuit |

### 2.6 Post-approval triggers (NEW in v0.2 rebuild — Stage 6)

| Event kind | Citation anchor | Notes |
|------------|-----------------|-------|
| Continuing review | 45 CFR 46.109(e) | Periodic re-approval |
| Amendment | 45 CFR 46.103(b)(4) | Re-runs only the affected check(s) |
| Reportable New Information (RNI) | 45 CFR 46.103(b)(5) (institutional reporting) | **Renamed v0.3** from "Adverse event" per SME (Rossano). RNI is the Huron-aligned term and captures unanticipated problems, noncompliance events, and serious adverse events — not adverse events alone. |

Each event is its own submission linked to the parent **study** (the new
top-level entity introduced in v0.3, see §2.8) via `study_id`. The
previous `parent_submission_id` linkage is retained for back-reference
where applicable.

**Totals after rebuild:** 13 (original) + 3 (jurisdictional) = **16
review checks** wired into the runtime. Determination outcomes (7 types)
and post-approval triggers (3 kinds) are workflow constructs, not
LLM-backed checks — but each still requires cited rationale on the
analyst-facing artifact.

### 2.8 Review types and document requirements (NEW in v0.3)

Stage 3 triage now resolves a submission to one of **seven** review
types (was three). Stage 4 review uses the type to determine the
expected document set, sourced from
[`corpus/document_requirements.yaml`](corpus/document_requirements.yaml)
(SME-owned content, same governance as `corpus/check_to_section.yaml`).

**The 7 review types:**

| Review type | Pathway | Subtype | Common name |
|-------------|---------|---------|-------------|
| `exempt` | Exempt | — | Exempt |
| `expedited_other` | Expedited | Other (incl. chart reviews) | Expedited — Other |
| `expedited_drug` | Expedited | Drug | Expedited — Drug |
| `expedited_device` | Expedited | Device | Expedited — Device |
| `convened_other` | Convened | Other | Full Board — Other |
| `convened_drug` | Convened | Drug | Full Board — Drug |
| `convened_device` | Convened | Device | Full Board — Device |

Per vocabulary discipline (§3 item 5), the canonical term is *convened*;
"Full Board" / "FB" appears only as a colloquial synonym in
analyst-facing copy.

**The 12 document kinds tracked at intake** (matrix columns):
Complete Application, Protocol, Consent, HIPAA Authorization,
IB / Drug Label, IFU / User Manual, 510(k)/PMA Order, IND/IDE FDA
Letter, Pharmacy Manual, Lab Manual, Survey, Recruitment Material. Plus
a catch-all `other` kind for materials outside the matrix.

**Requirement levels** in the YAML matrix:

- `Y` — required for this review type. Stage 4 surfaces a *missing
  required document* finding (severity major) if absent.
- `M` — conditional / "maybe" — required only if the corresponding
  study attribute is true (e.g. consent form is `M` for exempt research
  but `Y` once consent is being collected). Stage 4 surfaces an
  *advisory* note.
- `N` — not applicable; absent by default.

Stage 4 logic itself is in scope for Phase R5 (see SME_ROADMAP.md). The
data file lands in v0.3 so SMEs can validate the matrix while the
review runner is built.

### 2.7 Validator coverage

Every citation listed above is verified at test time to
resolve to a real corpus file (test:
[`tests/corpus/test_mapping_validates.py`](tests/corpus/test_mapping_validates.py)).

## 3. Hard constraints enforced in code

These are the design.md §3.3 constraints. Each is wired into the codebase, not
relying on prompt discipline alone.

1. **No hallucinated regulatory citations.** A CLI validator
   ([`python -m corpus.check_mapping validate`](src/corpus/check_mapping.py))
   exits non-zero if any cited section ID is missing from the corpus. The
   pytest suite invokes the same validator. **Demo proof:** delete one
   section file, the test fails loudly.
2. **No finding without paired evidence.** Every check produces a finding with
   both a source-document excerpt and a regulatory-section citation. The
   schema enforces this. (Wires up in Phase 7.)
3. **No automated determination.** Two mandatory human-in-the-loop gates —
   extraction confirmation (Phase 4) and triage classification (Phase 6) — sit
   in the pipeline before any 46.111 checklist runs.
4. **Every LLM call is audit-logged.** Every Anthropic call routes through
   [`src/llm/client.py`](src/llm/client.py), which writes a row to `llm_calls`
   recording prompt id+version, model, input/output SHA-256 hashes, latency,
   and token counts. Full text is persisted under `data/llm/{hash}.txt` so
   investigators can reconstruct any call.
5. **Vocabulary discipline.** "exempt", "expedited", "convened", "minimal
   risk", "greater than minimal risk" — never "no risk" or "high risk" — in
   code, prompts, UI, or tests. v0.3 adds the 7 review-type identifiers
   (`exempt`, `expedited_other`, `expedited_drug`, `expedited_device`,
   `convened_other`, `convened_drug`, `convened_device`), the post-approval
   term "Reportable New Information (RNI)" (never "adverse event" alone),
   and the Subpart D phrase "more than a minor increment over minimal
   risk" (per SME Rossano, v0.2 review).

## 4. PHI de-identification approach

Two stages, both tested ([`tests/deidentify/`](tests/deidentify/)).

### Stage 1 — Microsoft Presidio (deterministic)

Runs locally. Detects the HIPAA 18 identifiers using built-in recognizers
(PERSON, DATE_TIME, LOCATION, US_SSN, EMAIL_ADDRESS, PHONE_NUMBER, URL,
IP_ADDRESS, CREDIT_CARD, MEDICAL_LICENSE, US_DRIVER_LICENSE) plus custom
recognizers for clinical-trial context (MRN, study-site IDs).

- Source: <https://github.com/microsoft/presidio>
- spaCy NER backbone (`en_core_web_sm`) for the PERSON recognizer.

### Stage 2 — LLM verification (under BAA — design.md §10 Q4)

Runs the Presidio output through an Anthropic Claude call asking for any
remaining identifiers. On malformed output, retries once with a stricter
prompt; after a second failure, the document is flagged
`needs_human_review` and surfaced in the UI for the analyst.

**Open SME question:** Is the LLM verification path acceptable to the
institution's privacy office under a BAA, or do we ship in
*Presidio-only* mode? Code path is local to flip:
`Settings.phi_llm_verification_enabled = False` removes the LLM call without
schema or UI changes. See [design.md §10 Q4](design.md).

## 5. What we are asking the SMEs to validate

In priority order:

1. **Section 2 above — the 16 checks and their citations.** Are we mapping
   each check to the right regulatory anchors? Should any check be split,
   merged, renamed, or have additional citations added? *The §2.4
   jurisdictional gate prompts are now SME-approved (B1, 2026-06-10) and
   ship in the Stage 2 runner; continued mapping feedback is still
   welcome.*
2. **Section 1.5 — OHRP guidance scope.** *RESOLVED (A2, 2026-06-10): the
   three selected documents are ingested and Gate C cites the engagement
   guidance. No further action needed unless the scope should expand.*
3. **Section 4 — PHI de-id.** Is the Presidio + LLM-verification path
   acceptable to the privacy office? If not, we ship Presidio-only.
4. **Vocabulary.** Beyond the terms in §3 item 5, are there other terms the
   IRB office wants enforced (or banned) in the UI/output?
5. **Letter templates** (NEW in v0.2). Six draft templates (3 jurisdictional
   + 3 determination outcomes). SMEs review letterhead, salutation
   conventions, regulatory citations included.
6. **Severity rubric** (NEW). When is a finding *major* (PI must respond
   before approval) vs. *minor* (note for the convened meeting)?
   *Per SME (Rossano, v0.2): severity should map back to the .111
   approval criteria — anything that fails the criteria is major; minor
   changes that do not affect the criteria can move forward to the
   convened meeting. The "informational only" tier the engineering
   draft originally proposed is being dropped pending an example use
   case from the SMEs.*
7. **Post-approval event taxonomy** (NEW). What constitutes a Continuing
   Review vs. Amendment vs. RNI in your institution's vocabulary?
   *Per SME (Rossano): CR and Amendment are universally understood;
   "Reportable New Information (RNI)" replaces "Adverse Event" — the
   Huron-aligned term covers unanticipated problems, noncompliance
   events, and serious adverse events.*
8. **Document requirements matrix** (NEW in v0.3). The Y/M/N matrix in
   [`corpus/document_requirements.yaml`](corpus/document_requirements.yaml)
   is the SME's input encoded as data. SMEs validate each of the 7
   review types × 12 document kinds. The matrix shipped in v0.3 mirrors
   the spreadsheet provided by the SME team; corrections welcome inline.
9. **Seven-type review taxonomy** (NEW in v0.3). §2.8 above. Are the
   seven slots the right shape, or should any pathway (e.g. Convened
   Other) be split further (biospecimens, behavioral, etc.)?
10. **PHI de-identification priority.** *Per SME (Rossano): PHI is not
    typically submitted with an initial IRB application; the LLM-
    verification path can be deprioritized.* Logged for v0.4 scope
    review; no code change yet.
11. **FDA guidance scope** (open). *SME open question (Rossano, v0.2):
    do FDA guidance documents (21 CFR 50/56/312/812) enter scope at
    R5, or stay deferred?* Currently §7 lists FDA as out-of-scope; SMEs
    confirm or pull in.

## 6. Verification you can run today

Even before the pilot, you can verify the foundation:

| What | How | Expected |
|------|-----|----------|
| Every cited section resolves to real text | `make test` (runs the corpus validator) | **613 tests pass** (up from 187 at v0.4) |
| Citation registry is honest | `python -m corpus.check_mapping validate` | "OK — 25 citations across 16 checks all resolve." |
| Removing a section file is detected | Move `corpus/cfr_45_46/46_111.md` aside, re-run validator | Exits 1, lists 9 unresolved citations |
| PDF parsing baseline works | Upload `tests/fixtures/protocols/NCT04650555_BIO300.pdf` via the web UI | Parsed sections + Schedule of Activities table render |
| Branding pipeline works end-to-end | `BRAND_ADMIN_ENABLED=true make dev` + visit `/admin/brand`, point at `https://www.mit.edu` | Wizard completes; chrome themes; `audit_events` records each step |
| WCAG-AA refusal works | In Step 3 of the wizard, change the accent to `#d4a017` (gold on white = fails AA) | "Continue" button disables; a suggested substitute hex is offered |
| Retention sweeper writes tombstones, not hard deletes | Trigger via `POST /api/admin/retention/sweep` with a low test window | `documents.retention_purged_at` and `llm_calls.retention_purged_at` populated; row count unchanged |
| Audit log captures provider per LLM call | After any LLM call, query `SELECT provider, model FROM llm_calls;` | Provider column populated (`anthropic_direct`, etc.) |

## 7. What is *not* yet in scope

Listed for clarity (design.md §13):

- 21 CFR Parts 50, 56, 312, 812 (FDA / IND-IDE) — out until human-subjects path is shipped.
- Continuing review, modifications, reportable events.
- Subpart B/C/D-specific checklists (only applicability flags ship at MVP).
- Multi-IRB reliance, COI, CITI verification.
- PI self-check UI.
- Multi-institution or multi-IRB tenancy.

## 8. Open dependencies blocking subsequent phases

Carried forward from design.md §10, refreshed for the v0.2 rebuild:

| # | Dependency | Blocks | Status |
|---|------------|--------|--------|
| 1 | Partner's actual IRB application form | Rebuild Phase R3+ | **RESOLVED v0.4.1** (NYSPI/NKI/OMH OneAegis xForm export, provided by SME on 2026-05-25; see §12) |
| 2 | eIRB export format from partner | Rebuild Phase R2 | **RESOLVED v0.4.1** (OneAegis xForm PDF export is the canonical format; see §12) |
| 3 | Sync vs async analyst workflow | R8 | OPEN |
| 4 | PHI policy / BAA confirmation | R1 (defaulted) | OPEN — see §4 |
| 5 | Hosting environment | R8 | OPEN |
| 6 | OHRP guidance documents in scope | R3 (Gate C) | **RESOLVED 2026-06-10** (A2 — 3 guidance docs ingested into `corpus/ohrp_guidance/`; Gate C ships at prompt v2; see §1.5) |
| 7 | Institution's letter templates / letterhead | R6 | **RESOLVED 2026-06-10** (B2 + E1 — six templates SME-approved; letter `generator` is R6 work) |
| 8 | Stipulation language conventions | R6 | OPEN (E2) — last remaining R6 build blocker |
| 9 | Post-approval event taxonomy | R7 | RESOLVED v0.3 (CR / Amendment / RNI per SME) |
| 10 | Document requirements matrix accuracy | R5 | **Wired (R5)** — matrix drives Stage 4 expected-doc set; SME inline validation still welcome |
| 11 | Seven-type review taxonomy coverage | R4 | **RESOLVED / wired (R4)** — Stage 3 triage ships the 7-type taxonomy under C2/C3 |
| 12 | FDA guidance in/out of scope at R5 | R5 | OPEN (D3) — whether 21 CFR citations enter the drug/device checks |
| 13 | Branding extraction policy (public-website vision LLM) | Cross-cut | OPEN (NEW in v0.4) — see §11.1 |
| 14 | Admin-role provisioning model | R8 / cross-cut | OPEN (NEW in v0.4) — see §11.2 |
| 15 | Per-kind retention windows (days) | R8 / Privacy office | OPEN (NEW in v0.4) — see §11.4 |
| 16 | LLM provider acceptance under BAA (5 variants) | R8 / Privacy office | OPEN (NEW in v0.4) — see §11.5 |
| 17 | Encrypted settings key custody | R8 / IT Security | OPEN (NEW in v0.4) — see §11.6 |

## 9. What changed in v0.2 — system rebuild

This packet was first issued for v0.1 (Phases 1–3 foundation). The v0.2
rebuild realigns the system to the canonical 6-stage IRB workflow shown
in `IMG_6081.png`:

```
Stage 1 Intake → Stage 2 Jurisdictional → Stage 3 Triage → Stage 4 Review
              → Stage 5 Determination → Stage 6 Post-Approval
```

For SMEs, the four substantive changes from v0.1 are:

1. **Three new jurisdictional gate checks** (§2.4) running before triage,
   with three new draft determination letter templates. Letters are
   drafts; analyst confirms before issuance.
2. **Determination outcomes are now a system-tracked workflow** (§2.5),
   including the PI revision-stipulation loop for Contingent approvals.
   This was previously out of scope.
3. **Post-approval oversight is in scope** (§2.6) — continuing review,
   amendments, adverse events. Each is a child submission linked to the
   parent study.
4. **Stages are flexible, not linear** — a "Not Research" call at Stage
   2 short-circuits Stages 3 and 4. The audit log distinguishes "we
   evaluated and it doesn't apply" from "we didn't get to it."

What did **not** change:

- The hard constraints in §3 — every citation must resolve, every finding
  needs paired evidence, no automated determinations, full audit log,
  vocabulary discipline.
- The pinned local regulatory corpus is still canonical. The new
  [eCFR MCP](https://github.com/1102tools/federal-contracting-mcps/tree/main/servers/ecfr-mcp)
  integration is **refresh-only** — never invoked at runtime, never given
  to the LLM as a tool.
- The 13 v0.1 checks (§2.1–§2.3) are unchanged. The 3 jurisdictional gates
  are added on top, not replacing them.

The rebuild is staged in `SME_ROADMAP.md` (Phases R1–R8). Phase R1 is
docs + scaffold (the artifact you're reading is part of it).

## 10. What changed in v0.3 — Study layer + 7-type triage + RNI

v0.3 is a data-model and vocabulary update. It does not change Stages
2–6 logic; it changes the *shape of what those stages operate on*.

The updated 6-stage workflow diagram lives in
[`docs/workflow_v0_3.mmd`](docs/workflow_v0_3.mmd) (mermaid source) and
[`docs/workflow_v0_3.png`](docs/workflow_v0_3.png) (rendered snapshot).
Substantive changes vs. the v0.2 `IMG_6081.png`: Stage 1 now begins
with **Study Created (Draft) → Documents Attached → Submit for
Review** before the existing Administrative Pre-Screen; Stage 1
subtitle lists the 12 document kinds tracked at intake; Stage 3 fans
out to **seven** review types; Stage 4 boxes each carry a
required-docs check against `corpus/document_requirements.yaml`;
Stage 6 footer reads **Continuing Review · Amendments · Reportable
New Information (RNI)**.

```mermaid
flowchart TD
    subgraph S1["1 — INTAKE"]
        SC[Study Created<br/>Draft]
        DA["Documents Attached (1..N)<br/>Complete App · Protocol · Consent · HIPAA Auth<br/>IB/Drug Label · IFU · 510k/PMA · IND/IDE Letter<br/>Pharmacy Manual · Lab Manual · Survey · Recruitment"]
        SR[Submit for Review]
        PS[Administrative Pre-Screen<br/>Completeness and formatting]
        CP{Complete?}
        RTI[Return to Investigator]
        SC --> DA --> SR --> PS --> CP
        CP -- No --> RTI
    end
    subgraph S2["2 — JURISDICTIONAL DETERMINATIONS"]
        GA{"Gate A:<br/>Is it Research?"}
        GB{"Gate B:<br/>Human Subjects?"}
        GC{"Gate C:<br/>Institution Engaged?"}
        NR[Not Research<br/>letter issued]
        NHSR[NHSR Determination<br/>letter issued]
        NE[Not Engaged<br/>letter issued]
        GA -- Yes --> GB
        GA -- No --> NR
        GB -- Yes --> GC
        GB -- No --> NHSR
        GC -- No --> NE
    end
    subgraph S3["3 — TRIAGE and CLASSIFICATION"]
        RL["Determine Review Type<br/>(7 types)"]
        T1[Exempt]
        T2[Expedited — Other]
        T3[Expedited — Drug]
        T4[Expedited — Device]
        T5[Convened — Other]
        T6[Convened — Drug]
        T7[Convened — Device]
        RL --> T1
        RL --> T2
        RL --> T3
        RL --> T4
        RL --> T5
        RL --> T6
        RL --> T7
    end
    subgraph S4["4 — REVIEW"]
        ER["Exempt Review<br/>staff determination<br/>required-docs check vs YAML matrix"]
        XR["Expedited Review<br/>Chair / designated member<br/>required-docs check vs YAML matrix"]
        CVR["Convened Review<br/>convened meeting<br/>required-docs check vs YAML matrix"]
        T1 --> ER
        T2 --> XR
        T3 --> XR
        T4 --> XR
        T5 --> CVR
        T6 --> CVR
        T7 --> CVR
    end
    subgraph S5["5 — DETERMINATION"]
        DEC{Decision?}
        APR[Approval Issued]
        CON[Contingent Approval]
        DEF[Returned to PI<br/>Deferred / Disapproved]
        REV[PI Submits Revisions<br/>Response to stipulations]
        ADQ{Adequate?}
        ER --> DEC
        XR --> DEC
        CVR --> DEC
        DEC -- Approved --> APR
        DEC -- Contingent --> CON
        DEC -- "Deferred / Disapproved" --> DEF
        CON --> REV
        REV --> ADQ
        ADQ -- No --> REV
        ADQ -- Yes --> APR
    end
    subgraph S6["6 — POST-APPROVAL OVERSIGHT"]
        SA[Study Approved<br/>letter sent to PI]
        PA["Continuing Review · Amendments · Reportable New Information (RNI)"]
    end
    CP -- Yes --> GA
    GC -- Yes --> RL
    APR --> SA
    SA --> PA
    classDef neg fill:#C73B3B,color:#fff,stroke:#902020;
    classDef pos fill:#3AAB5C,color:#fff,stroke:#1E6E3A;
    classDef contingent fill:#E0A53D,color:#fff,stroke:#9C6F1C;
    classDef intake fill:#3D6FE0,color:#fff,stroke:#1F4297;
    class SC intake;
    class NR,NHSR,NE,DEF,RTI neg;
    class APR,SA,PA pos;
    class CON contingent;
```


**1. Study is now the top-level entity.** A *Study* (title, PI, optional
description) owns one or more *Submissions*; each Submission owns one
or more *Documents*. The dashboard lists studies, not submissions. The
intake UX is now: create a draft study → attach documents → submit for
review. Existing review/determination/post-approval workflows continue
to operate at the Submission level. See [design.md §5.x] and the v0.3
design spec.

**2. Multi-document intake.** The single-file upload form is replaced
by a study workspace where documents are attached over time. Documents
parse + de-identify in the background as they arrive. "Submit for
review" is the new Stage 1 → Stage 2 transition trigger.

**3. Seven-type review taxonomy.** Stage 3 triage was three pathways
(Exempt, Expedited, Convened); v0.3 expands to seven (§2.8). Stage 4
will consume the new
[`corpus/document_requirements.yaml`](corpus/document_requirements.yaml)
matrix.

**4. RNI replaces "Adverse Event."** Per SME (Rossano, comments 43 +
62 on v0.2 review). All UI strings, code enum values, and letter
templates referencing adverse events are updated to RNI. The
post-approval Stage 6 footer in the workflow diagram changes
accordingly.

**5. Vocabulary additions.** Seven review-type identifiers, the "more
than a minor increment over minimal risk" Subpart D phrase, and RNI
(see §3 item 5).

**6. SME corrections folded in.** Expedited Review Categories moved
out of the OHRP-guidance section (§1.5), Subpart D vocabulary added,
PHI de-id reprioritized per SME guidance (§5 item 10).

**What did not change in v0.3:**

- The 6-stage workflow shape. Stage names, ordering semantics, and
  applicability model are unchanged.
- The hard constraints (§3) — citations resolve, evidence paired,
  determinations human-gated, audit log complete, letters drafts only.
- The 13 v0.1 checks (§2.1–§2.3) + 3 v0.2 jurisdictional gates (§2.4)
  + 7 v0.2 determination outcomes (§2.5). All carry over unchanged.

## 11. What changed in v0.4 — operational governance topics

v0.4 lands five operational subsystems alongside the 6-stage product spine.
**The 6-stage workflow itself, the regulatory checks, the citations, and
the hard constraints from §3 are unchanged.** Everything below is
cross-cutting plumbing that SMEs and the privacy/security office should
validate before the pilot.

Substantive product changes since v0.3: none. Stages 2–6 logic, the 16
review checks, and the letter templates are unchanged from v0.3. The new
items below are governance and operational mechanisms.

### 11.1 Adaptive institution branding — public-website vision LLM

**What ships:** a setup wizard at `/admin/brand` that takes the
institution's website URL, renders the page in a headless browser, scrapes
deterministic candidates (favicon, theme-color, Google Fonts links), takes
a screenshot for k-means dominant-color sampling, and then calls **Claude
vision** with all of that to rank the best primary/secondary/accent
colors, the heading and body fonts, the corner-radius language, and the
light/dark intent. The analyst confirms each token in Step 3, sees a live
preview in Step 4, and clicks Confirm. The server re-runs a **WCAG-AA**
contrast check on confirm and refuses any kit with failing tokens (4.5:1
for text, 3:1 for UI).

Kits are versioned + rollback-able. Every extraction creates an immutable
`brand_kit_versions` row; the singleton `institution_brand` points to the
active one. Logos and font files are stored content-addressed in
`{STORAGE_DIR}/brand/{sha256}.{ext}` — same pattern as LLM blobs.

**What we're asking the SMEs:**

1. **Is the vision-LLM-on-public-institution-website pattern acceptable?**
   The screenshot is of a publicly-accessible page; no PHI, no consent
   forms, no protocols are ever sent. But the vision call (a) goes to
   Anthropic by default, and (b) audit-logs the URL + the screenshot
   hash. Confirm that's OK, and which provider/account it should run
   under.
2. Is the **analyst-confirm gate** before the kit goes live sufficient?
   (Same pattern as letters: draft → confirm.)
3. Is the **strict-AA refusal** the right policy, or should there be an
   explicit-acknowledgement escape hatch for institutions whose
   canonical brand color happens to fail AA?
4. Should `verify-brand-current` (drift check) run on a schedule, or
   stay analyst-triggered?

### 11.2 OIDC auth + users + roles

**What ships:** every API route except `/api/healthz` requires a session.
OIDC sign-in lands either against the bundled Authentik broker (default)
or directly against an institutional IdP (configurable in the admin
panel). The `users` table carries `subject_id` (OIDC `sub` — stable
identity), `email`, `display_name`, `institution`, and `role ∈
{user, admin}`. Admin role is required for `/api/admin/*` and the
branding wizard.

`audit_events` is now joined to `users` via a nullable `user_id_fk`
column; pre-auth rows keep the legacy string `user_id` field for
grep-friendly continuity.

**What we're asking the SMEs and IT:**

1. **Which IdP is canonical?** Authentik bundle for the pilot, or
   direct to the institutional IdP? OAuth/OIDC discovery URL?
2. **OIDC claim mapping** — which IdP claim maps to `institution`?
   Which maps to `display_name`? Is `email` stable enough to surface
   in the audit log?
3. **Admin-role provisioning** — who decides? Default is "first
   sign-in is auto-admin if the users table is empty, every subsequent
   user is `user`-role." Confirm that's acceptable, or specify the
   real provisioning flow.
4. **Session lifetime + revocation** — what's the inactivity window?
   Does sign-out at the IdP revoke the IRB Explorer session? (Today:
   sessions are JWT-backed with a 12 h lifetime; sign-out clears
   client cookie only.)

### 11.3 Admin panel — 5 tabs of runtime config

**What ships:** the admin panel at `/admin` (admin-role only) exposes
runtime configuration through a **Fernet-encrypted** settings store
(`app_settings` table). Five tabs:

1. **Auth** — OIDC issuer, client id, secret (sealed), mode toggle.
2. **Storage** — local vs S3-compatible backend, bucket, credentials.
3. **LLM** — provider + model per call type (de-id verification,
   jurisdictional gates, branding vision).
4. **Retention** — sweep cadence + per-document-kind retention windows.
5. **Users** — list, search, role promotion/demotion.

Settings are read through `src/settings/store.py`; no other code touches
the table directly. The encryption key (`SETTINGS_ENCRYPTION_KEY`) is
required at startup.

**What we're asking the SMEs and IT:**

1. **Who has admin access?** Should the IRB Director, the IT Security
   officer, or both?
2. **Change-control trail** — every settings change writes an
   `audit_events` row with the prior value (encrypted). Is that
   sufficient for an audit, or do we need a separate change-log
   surface for the compliance office?
3. **Tab gating** — should *all* admin-role users see all five tabs,
   or do we need finer-grained sub-roles (e.g., "auth admin" vs "LLM
   admin" vs "retention admin")?

### 11.4 Retention sweeper + tombstones

**What ships:** a scheduled sweeper (`src/retention/sweeper.py`) that
deletes the **blob files** for `documents` and `llm_calls` rows whose
age exceeds the configured per-kind retention window. The DB rows are
**not** deleted — they receive a tombstone (`retention_purged_at`
timestamp) so the audit trail survives. Every sweep audit-logs the
counts per kind.

Configurable per-kind windows in the admin panel:

- **Document kinds** (12 of them: protocols, consents, etc.) — each
  has its own retention window.
- **LLM call blobs** — separate window. Hashes remain in the audit log
  forever.

**Resolved since v0.4 (G4 headline, SME 2026-06-08):** the retention
anchor is now **three years after the study closes** (per OHRP / 45 CFR
46.115(b)). The sweeper is re-anchored on study closure — open-study
records never purge, and the clock starts at `studies.closed_at` (set
via `POST /api/studies/{id}/close`). The per-kind windows and the
sub-questions below remain open.

**What we're asking the SMEs and Privacy:**

1. **The actual windows in days, per kind** (relative to the resolved
   3-years-after-closure anchor). No sensible defaults exist — these
   need a Records-Management policy. The IRB office's institutional
   records-retention schedule is the most likely source.
2. **Should tombstoning survive a determination?** A determined
   submission's documents — keep the blobs for the appeal window? For
   the full IRB record-retention period? Forever?
3. **PHI vs non-PHI tier** — should de-identified documents stay
   longer than originals? (Currently treated as one tier.)
4. **Sweeper cadence** — nightly? Weekly? Manually triggered?

### 11.5 Multi-provider LLM gateway

**What ships:** `src/llm/client.py` now accepts a `provider` argument
on every call. Five provider variants supported:

- `anthropic_direct` — Anthropic's API directly.
- `anthropic_bedrock` — Anthropic via AWS Bedrock (BAA-eligible).
- `anthropic_vertex` — Anthropic via GCP Vertex (BAA-eligible).
- `openai_direct` — OpenAI's API directly.
- `azure_openai` — OpenAI via Azure (BAA-eligible).

Per-call-type provider selection lives in the admin panel's LLM tab,
so PHI verification can use a BAA-covered Bedrock endpoint while
non-PHI brand extraction uses anthropic_direct. The audit log captures
`provider` on every `llm_calls` row.

**What we're asking the SMEs and Privacy:**

1. **Which providers are acceptable under the institution's BAA?**
   Today's three BAA-eligible variants are anthropic_bedrock,
   anthropic_vertex, and azure_openai.
2. **Default model per call type** — these are settable per
   institution. We need the SMEs to confirm the defaults aren't
   silently downgraded.
3. **Should `anthropic_direct` and `openai_direct` be **disabled** in
   production, with only the BAA-eligible variants reachable? (Today
   the admin can pick any of the five.)

### 11.6 Encrypted settings store — key custody

**What ships:** `app_settings` stores per-group config (auth, storage,
llm, retention) as Fernet-encrypted JSON. The Fernet key is loaded from
`SETTINGS_ENCRYPTION_KEY` at startup. Without the key, the app refuses
to start.

**What we're asking the SMEs and IT Security:**

1. **Key custody** — who holds the production key? How is it rotated?
2. **Key escrow** — is there a recovery path if the key is lost?
   (Today: the answer is "restore from your secrets-manager backup or
   re-enter the settings from scratch.")
3. **Storage-of-keys policy** — institution's secrets-management
   service (1Password, HashiCorp Vault, AWS Secrets Manager, GCP
   Secret Manager)?

### 11.7 What did not change in v0.4

- The 6-stage workflow shape. Stage names, ordering semantics,
  applicability model — unchanged.
- The hard constraints (§3) — citations resolve, evidence paired,
  determinations human-gated, audit log complete, letters drafts only.
  Added an 8th hard constraint: **brand kits are drafts until
  confirmed; server re-runs WCAG-AA on confirm.**
- The 13 v0.1 checks (§2.1–§2.3) + 3 v0.2 jurisdictional gates
  (§2.4) + 7 v0.2 determination outcomes (§2.5) + 7-type triage
  (§2.8). All carry over unchanged.
- The pinned local regulatory corpus is still canonical at runtime.
- All LLM calls (including the new vision call for branding) still
  go through `src/llm/client.py` with full audit logging.

## 12. What the partner form tells us (v0.4.1)

The NYSPI IRB Protocol Form lives at
[tests/fixtures/applications/Example of an IRB application - OMH.pdf](tests/fixtures/applications/README.md).
This is an export from **OneAegis**, the enterprise IRB platform NYSPI uses
(the same product family as Huron's IRB suite, related vocabulary).

### 12.1 What's confirmed

- **Submission types** match the v0.3 design: `New Study Application`,
  `Modification Form`, `Personnel Changes ONLY Modification Form`. No
  surprises for the Study/Submission layer (SME_REVIEW.md §2.8 + design.md
  §5.7 hold).
- **IRB-of-record selection** is built into the form itself: NYSPI / NKI
  / External. This means **reliance flow is first-class** in the
  partner's workflow, not an edge case.
- **Subparts B/C/D applicability** is captured explicitly:
  - Subpart C (Prisoners) — full applicability check including the
    "epidemiological research" Secretarial-waiver category, plus a
    "Will prisoners be randomized into a control group?" gate.
  - Subpart D (Children) — risk:benefit category selector,
    Wards-of-the-State subsection.
  - Subpart B (Pregnant Women, Fetuses, Neonates) — full applicability
    with sub-distinctions: pregnant women, neonates 0–28 days, "after
    delivery / placenta / dead fetus / fetal material" (45 CFR 46.206).
  - "Individuals with impaired decision making" subsection (capacity
    assessment, who determines competency).
- **Consent waiver taxonomy** matches: Waiver of Signed Consent,
  Alteration to Consent, Full Waiver of Consent. Each has its own
  sub-form.
- **Drug/device flow** uses the FDA path-aware fields the v0.3 design
  assumed: IND number, IND holder, FDA correspondence; IDE number, IDE
  holder, FDA documentation, 510(k)/PMA marketing path, IDE exemption
  under 21 CFR 812.
- **Identifiable-information handling** is a top-level field group
  (data/specimen identifiers retained vs removed; future-research
  consent option).
- **Return of clinically relevant results** is a top-level concept (not
  reducible to a generic safety-monitoring field).

### 12.2 New matrix-validation asks for SMEs

The shipped `corpus/document_requirements.yaml` has 12 document kinds.
The partner form makes some of those kinds explicit attachment slots and
adds some that aren't in the matrix yet:

**Likely missing rows in the matrix** (the form has explicit upload
slots, but our matrix doesn't track them):

| Document kind in OMH form | Currently in matrix? | SME question |
|---|---|---|
| Reliance Request | No | Should we track separately, or fold into `complete_application` for reliance studies? |
| Primary IRB Approval Letter (for reliance) | No | Required when IRB-of-record is External. New row in matrix? |
| Engagement Checklist (reliance) | No | Same as above. New row? |
| DSMB / DMC monitoring plan (when not described in protocol) | No | New row, or treat as a `protocol` sub-document? |
| COI Verification Worksheet | No | Per-person attachment. New row? |
| CV / Resume (per personnel) | No | Form attaches per-person CV. Out of scope, or new row? |

**Likely matrix rows that need clarification against the form** (matrix
has the row, but the OMH form does not surface a distinct upload slot):

| Matrix row | OMH form treatment | SME question |
|---|---|---|
| `hipaa_auth` | Not a distinct upload; appears to be embedded in consent flow | Does NYSPI ever submit HIPAA auth as a separate document, or is it always combined with consent? |
| `ifu_user_manual` | Device section captures the device name + manufacturer; no distinct IFU upload field | Does NYSPI require IFU as a separate document, or is the device section sufficient? |
| `pharmacy_manual` | Not surfaced as a top-level upload in this sample | Required for drug studies at NYSPI? If yes, where in the form does it get attached? |
| `lab_manual` | Same | Same as above. |
| `survey` | "Interview/Focus group" appears as a checkbox in Research Procedures but no distinct upload | Where do survey instruments get attached at NYSPI? |

### 12.3 What this lets engineering start

With the form schema in hand, Phase R3+ work can begin. The next
engineering deliverables (subject to the brainstorming + design pass):

1. A Pydantic schema mirroring the OneAegis xForm field set, derived
   from the OMH form.
2. A docling-based field extractor that maps PDF text regions →
   Pydantic schema fields, with per-field confidence scoring.
3. Golden-file tests against the OMH PDF and the SIU comparator
   (`irb-application1.pdf`) to verify the extractor isn't shape-locked
   to OneAegis.
4. A first-pass jurisdictional gate runner that consumes extracted
   Subpart B/C/D fields to produce gate decisions for analyst review.

None of this changes Stages 2–6 logic, the 16 review checks, or the
hard constraints from §3. It's net-new R3 capability the schema unlock
enables.

---

Comments and corrections back to the engineering team via the project channel
or by editing this file directly with tracked changes. v0.5 lands when
SMEs sign off on §5 items 1–11 **and** §11.1–§11.6 **and** the §12.2
matrix-validation asks.
