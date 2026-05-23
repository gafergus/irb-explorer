# IRB Explorer — SME Review Packet

**Version 0.3 — 2026-05-19.** Adds the Study layer + multi-document intake,
expands triage from 3 pathways to 7 review types, introduces the document
requirements matrix (`corpus/document_requirements.yaml`), and adopts
Rossano's "RNI" (Reportable New Information) terminology in place of
"Adverse Event." See §10 for the full v0.3 change list. Prior version
history: v0.2 (Stage rebuild), v0.1 (Phases 1–3 foundation).

This document is for Michael Rossano and Melissa Scotti who will validate the
foundational behavior of the IRB Explorer pre-review system before the pilot work begins. Phases 1–3 of the build are complete (see [design.md](design.md)
§11). Phases 4+ (field extraction, completeness, consistency, triage, 46.111
checklist, findings workspace, report generation) depend on validation here
plus the institutional partner's actual application form (design.md §10 Q1).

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
- **45 CFR 46.111** — Criteria for IRB approval of research. Anchors **8 of 13** mapped checks (risks minimized; risk/benefit; equitable selection; informed consent; documentation of consent; data monitoring; privacy/confidentiality; vulnerable populations).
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

`corpus/ohrp_guidance/` is empty as of corpus version 0.1.0. We are asking the
SMEs to select which OHRP guidance documents enter scope. Candidates:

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

## 2. The 13 review checks (current `check_to_section.yaml`)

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

The third gate's citation lands in `corpus/ohrp_guidance/` once the SMEs
choose which version of the engagement guidance is in scope (this is the
OHRP guidance question from §1.5 — it now blocks Stage 2 specifically).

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
   merged, renamed, or have additional citations added? **Pay special
   attention to §2.4 jurisdictional gates** — these are new in v0.2 and
   the gate prompts have not been SME-reviewed yet.
2. **Section 1.5 — OHRP guidance scope.** Which guidance documents enter the
   pinned corpus for v0.1? Specifically blocks Gate C in §2.4.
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
| Every cited section resolves to real text | `make test` (runs the corpus validator) | All 24 tests pass |
| Citation registry is honest | `python -m corpus.check_mapping validate` | "OK — 22 citations across 13 checks all resolve." |
| Removing a section file is detected | Move `corpus/cfr_45_46/46_111.md` aside, re-run validator | Exits 1, lists 9 unresolved citations |
| PDF parsing baseline works | Upload `tests/fixtures/protocols/NCT04650555_BIO300.pdf` via the web UI | Parsed sections + Schedule of Activities table render |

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
| 1 | Partner's actual IRB application form | Rebuild Phase R3+ | OPEN |
| 2 | eIRB export format from partner | Rebuild Phase R2 | OPEN |
| 3 | Sync vs async analyst workflow | R8 | OPEN |
| 4 | PHI policy / BAA confirmation | R1 (defaulted) | OPEN — see §4 |
| 5 | Hosting environment | R8 | OPEN |
| 6 | OHRP guidance documents in scope | R3 (Gate C) | OPEN — see §1.5 |
| 7 | Institution's letter templates / letterhead | R6 | OPEN (NEW in v0.2) |
| 8 | Stipulation language conventions | R6 | OPEN (NEW in v0.2) |
| 9 | Post-approval event taxonomy | R7 | RESOLVED v0.3 (CR / Amendment / RNI per SME) |
| 10 | Document requirements matrix accuracy | R5 | OPEN — matrix shipped v0.3, SME validation pending |
| 11 | Seven-type review taxonomy coverage | R4 | OPEN (NEW in v0.3) |
| 12 | FDA guidance in/out of scope at R5 | R5 | OPEN (NEW in v0.3) |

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

---

Comments and corrections back to the engineering team via the project channel
or by editing this file directly with tracked changes. v0.4 lands when
SMEs sign off on §5 items 1–11.
