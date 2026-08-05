# SME Asks — Consolidated, Self-Contained Checklist

**For:** Michael Rossano, Melissa Scotti (and where noted, Privacy / IT Security / IT / Records Management).
**Sources consolidated here:** SME_REVIEW.md §1.5 + §2 + §3 + §4 + §5 + §7 + §11 + §12, SME_ROADMAP.md per-phase asks, design.md §10, the 6 letter template drafts, the citation registry, the document-requirements matrix, and the OHRP guidance directory README.
**Last updated:** 2026-08-04. Source-doc versions inlined here: SME_REVIEW v0.4.1, SME_ROADMAP v0.4.2. New this update: **§SP (Steer-and-Rerun provenance)** and **§VD (Voice Dictation)**, alongside the element-feedback and dictation features that shipped 2026-08-04. SP1 is the important one — steer-rerun opens the *inverse* of hard constraint #3 (an analyst arguing a finding into existence while the audit trail credits the model), and engineering has capped and instrumented it but cannot decide what the record should CALL such a finding. VD2 asks for 2–3 minutes of recorded analyst speech, which is what would let us pick the speech model on evidence. Also new this update: **§HV (House Voice)** — six asks covering how generated prose reads, added alongside the house-voice mechanism that shipped 2026-08-04. HV2 (prose exemplars) is the highest-value single item in this document: it is what turns "sounds like an IRB analyst" from a judgement call into something measurable. HV3 flags a live contradiction between the vocabulary rules and the SME-drafted `approved.md` template. Previous update (2026-06-11): C2 and C3 marked RESOLVED (06.08.26 answer packet; both encoded in the triage classifier prompt v1), and a note under G4 — the closure re-anchor shipped with R4; G4 sub-questions 2–5 remain the open part. Before that (2026-06-10): B3.3 (proposed reason-code enums from `corpus/suggestion_catalog.yaml`) and G7 (signal consent-clause wording) — both tied to the cross-institutional signal subsystem, design.md §21.

This document is **self-contained** — every linked source has its key text inlined so SMEs don't need to click through. Repo file paths are still listed for engineering reference.

Status legend:
- **OPEN** — needs SME input
- **PARTIAL** — SME guidance received, more needed
- **RESOLVED** — closed; kept here for traceability
- **DEFERRED** — SME-acknowledged, scheduled for a later phase

Items marked 🔴 are **rate-limiters** — engineering cannot reasonably ship the dependent code without an SME answer.

---

## A. Foundation — content + vocabulary

### A1. Validate the 16 review checks and their citations

**Status:** **RESOLVED 2026-06-08** — all 16 check citations confirmed per SME answer packet (Rossano/Scotti 06.08.26); no check split, merged, or renamed (A1.2 Q7: "No"). **REOPENED IN PART 2026-08-02 — see A1.4.**
**Blocks:** R3 (jurisdictional gates), R5 (review runner)
**Files:** `corpus/check_to_section.yaml`, source-of-truth in SME_REVIEW.md §2.1–§2.6

#### A1.1 — Inlined: the full current citation registry

This is the verbatim content of `corpus/check_to_section.yaml`. Engineering modifies the file; SMEs amend the citations.

**§ 46.111 approval criteria (Subpart A — convened review):**

| Check ID | Citations | What the system asks |
|---|---|---|
| `risks_minimized` | 45 CFR 46.111(a)(1) | Risks to subjects are minimized: (i) by using procedures consistent with sound research design that do not unnecessarily expose subjects to risk, and (ii) whenever appropriate, by using procedures already being performed on the subjects for diagnostic or treatment purposes. **(corrected 2026-08-02 — was (a)(1) + (a)(2); see A1.4)** |
| `risks_reasonable_to_benefits` | 45 CFR 46.111(a)(2) | Risks to subjects are reasonable in relation to anticipated benefits, if any, to subjects, and the importance of the knowledge that may reasonably be expected to result. The IRB considers only risks and benefits resulting from the research, as distinguished from therapies subjects would receive anyway; long-range effects of applying the knowledge gained are outside its purview. **(criterion text completed 2026-08-02; see A1.4)** |
| `equitable_selection` | 45 CFR 46.111(a)(3) | Selection of subjects is equitable, taking into account the purposes of the research and the setting in which it will be conducted. |
| `informed_consent` | 45 CFR 46.111(a)(4), 46.116 | Informed consent will be sought from each prospective subject or the subject's legally authorized representative, in accordance with and to the extent required by § 46.116. |
| `documentation_of_consent` | 45 CFR 46.111(a)(5), 46.117 | Informed consent will be appropriately documented or appropriately waived in accordance with § 46.117. |
| `data_monitoring` | 45 CFR 46.111(a)(6) | When appropriate, the research plan makes adequate provision for monitoring the data collected to ensure the safety of subjects. |
| `privacy_confidentiality` | 45 CFR 46.111(a)(7) | When appropriate, there are adequate provisions to protect the privacy of subjects and to maintain the confidentiality of data. |
| `vulnerable_populations_protections` | 45 CFR 46.111(b) | When some or all of the subjects are likely to be vulnerable to coercion or undue influence (children, prisoners, individuals with impaired decision-making capacity, economically or educationally disadvantaged persons), additional safeguards have been included to protect their rights and welfare. |

**Pathway eligibility:**

| Check ID | Citations | What the system asks |
|---|---|---|
| `exempt_eligibility` | 45 CFR 46.104 | Eligibility for one of the exempt categories under § 46.104, and any required limited IRB review elements. |
| `expedited_eligibility` | 45 CFR 46.110 | Eligibility for expedited review under § 46.110: research presents no more than minimal risk and falls within an OHRP-published expedited category. |

**Subpart applicability flags** (flags only at MVP; subpart-specific checklists deferred):

| Check ID | Citations | What the system flags |
|---|---|---|
| `subpart_b_applicability` | 45 CFR 46.201, 46.204 | Whether the research involves pregnant women, human fetuses, or neonates such that Subpart B applies. |
| `subpart_c_applicability` | 45 CFR 46.301, 46.305 | Whether the research involves prisoners as subjects such that Subpart C applies. |
| `subpart_d_applicability` | 45 CFR 46.401, 46.404, 46.405, 46.406, 46.407 | Whether the research involves children such that Subpart D applies, and which approval category (.404 / .405 / .406 / .407) is in play. |

**Jurisdictional gates (new in v0.2 rebuild — Stage 2):**

| Check ID | Citations | Letter drafted on "No" |
|---|---|---|
| `is_research` | 45 CFR 46.102(l) | `not_research` |
| `human_subjects` | 45 CFR 46.102(e) | `nhsr` (Not Human Subjects Research) |
| `institution_engaged` | OHRP "Engagement of Institutions" guidance | `not_engaged` |

The third gate's citation lands in `corpus/ohrp_guidance/` once the SMEs choose which version of the engagement guidance is in scope (see A2).

**Determination outcomes (new in v0.2 rebuild — Stage 5):** Each outcome requires evidence + cited rationale even though the outcome itself is the analyst's call:

| Outcome | Citation anchor for letter | Notes |
|---|---|---|
| `approved` | 45 CFR 46.111 (criteria satisfied) | Standard approval letter |
| `contingent` | 45 CFR 46.111 (specific stipulations) | PI revision-stipulation loop |
| `deferred` | 45 CFR 46.111 (criteria not yet satisfiable) | Returned to PI |
| `disapproved` | 45 CFR 46.111 (criteria cannot be satisfied) | Returned to PI |
| `not_research` | 45 CFR 46.102(l) | From Stage 2 short-circuit |
| `nhsr` | 45 CFR 46.102(e) | From Stage 2 short-circuit |
| `not_engaged` | OHRP engagement guidance | From Stage 2 short-circuit |

**Post-approval triggers (new in v0.2 — Stage 6):**

| Event kind | Citation anchor | Notes |
|---|---|---|
| Continuing review | 45 CFR 46.109(e) | Periodic re-approval |
| Amendment | 45 CFR 46.103(b)(4) | Re-runs only the affected check(s) |
| Reportable New Information (RNI) | 45 CFR 46.103(b)(5) | Renamed v0.3 from "Adverse event" per SME Rossano. Huron-aligned umbrella covering unanticipated problems, noncompliance events, and serious adverse events. |

**Totals:** 13 (original) + 3 (jurisdictional) = **16 review checks** wired into the runtime. Determination outcomes (7 types) and post-approval triggers (3 kinds) are workflow constructs, not LLM-backed checks — but each still requires cited rationale on the analyst-facing artifact.

#### A1.2 — Specific questions for SMEs

1. For each .111 check above (8 checks): is the mapped CFR section the right anchor, or should additional sections be cited?
2. For each pathway eligibility check (2 checks): same question.
3. For each Subpart applicability flag (3 checks): same question.
4. For each jurisdictional gate (3 gates): same question; specifically does Gate C cite the right OHRP guidance (see A2 below)?
5. For each determination outcome (7 outcomes): is the citation anchor right for the letter?
6. For each post-approval trigger (3 triggers): is the citation right?
7. Should any check be split, merged, renamed, or have additional citations added?

#### A1.4 — § 46.111 risk-criteria corrections (2026-08-02) — PENDING RATIFICATION

**Status:** OPEN — engineering has applied three corrections; SME sign-off
requested. `corpus/check_to_section.yaml` is SME-owned for citation content,
so these ship marked pending until confirmed.
**Trigger:** SME report — ".111 criteria — Risk (approval criteria) was left
out or incorrect."

Engineering audited § 46.111 against the shipped checks and found three
distinct defects. All three are fixed on `main`; each is described below with
what changed and why, for ratification or reversal.

**1. `risks_reasonable_to_benefits` — criterion was materially incomplete.**
The prompt stated only the first sentence of (a)(2). The regulation's two
limiting clauses were absent from the text the model was told to apply:

> …the IRB should consider **only those risks and benefits that may result
> from the research** (as distinguished from risks and benefits of therapies
> subjects would receive even if not participating in the research). The IRB
> **should not consider possible long-range effects** of applying knowledge
> gained in the research…

Both are now restored verbatim. `PROMPT_VERSION` → `v2`. This is the most
consequential of the three: without those clauses the check had no instruction
to exclude standard-of-care risk, which is the dominant false-positive mode for
this criterion (and directly relevant to the still-open D1 Q4 ask).

**2. `risks_minimized` — cited a criterion belonging to another check.**
Listed both (a)(1) and (a)(2); (a)(2) is the risk/benefit criterion owned by
`risks_reasonable_to_benefits`. Every other check maps 1:1 to its own
subsection. Now cites (a)(1) only, with the (i)/(ii) prongs stated verbatim.
`PROMPT_VERSION` → `v2`.

Secondary effect worth noting: because subsection IDs resolve to the parent
section file, citing both caused the **full § 46.111 text to be injected twice**
into that check's prompt. Now injected once.

**3. `exempt_eligibility` — § 46.111(a)(8) was cited nowhere in the system.**
The check's description claimed to cover "any required limited IRB review
elements," but cited only § 46.104. (a)(8) is the one criteria set that
*replaces* the (a)(1)–(7) determinations rather than supplementing them — for
§ 46.104(d)(7) broad consent the IRB instead makes three specific
determinations about broad consent, its documentation, and storage changes.
Now cited and stated. `PROMPT_VERSION` → `v2`.

**Questions for the SME:**

1. Confirm the three corrections above, particularly #1 — is restoring the two
   limiting clauses the right read of what was "left out"?
2. Was there a *fourth* risk-criteria problem we did not find? The original
   report was brief and we would rather ask than assume.
3. #3 raises a scope question: should limited IRB review be its **own** check
   with its own routing, rather than a clause inside `exempt_eligibility`? It
   is the only place in .111 where the criteria set is substituted wholesale,
   so it may deserve its own prompt. That is a build decision we have not made.
4. Note for the severity rubric (A5): major/minor is currently described as
   failing "a .111(a)(1)–(7) or (b) criterion," which omits (a)(8). Should an
   (a)(8) failure under limited IRB review carry the same severity semantics?

---

### A2. OHRP guidance scope decision

**Status:** **RESOLVED 2026-06-10** — SME response: "Approve — there are
other guidance docs that need to be considered as we go along (i.e. UP
guidance, continuing review guidance) — but these are fine for now." The
three candidate documents enter the pinned corpus for v0.1; additional
guidance (UP, continuing review) lands in later cycles.
**Blocks:** R3 Gate C specifically; R5 if any check needs OHRP-guidance citation
**Files:** `corpus/ohrp_guidance/README.md` (currently empty)

#### A2.1 — Inlined: the directory README

> # OHRP Guidance Documents
>
> This directory holds OHRP guidance documents that supplement 45 CFR 46. **Empty as of corpus version 0.1.0** — the SME picks which guidance documents are in scope before any are added.
>
> When guidance lands here, follow the same conventions as `cfr_45_46/`:
>
> - One markdown file per guidance document, file name keyed to the document slug
> - Frontmatter: `section_id`, `citation`, `version`, `source_url`, `retrieved`
> - Content under `## ` headings, body in markdown
> - Bump `corpus/VERSION` after SME review
> - Add citations to `corpus/check_to_section.yaml` where the guidance maps onto an existing review check

#### A2.2 — Candidate OHRP documents (from SME_REVIEW.md §1.5)

- **Engagement of Institutions in Human Subjects Research** — https://www.hhs.gov/ohrp/regulations-and-policy/guidance/guidance-on-engagement-of-institutions/index.html
- **Informed Consent FAQs** — https://www.hhs.gov/ohrp/regulations-and-policy/guidance/faq/informed-consent/index.html
- **Vulnerable Populations** (Subpart B/C/D-specific FAQs) — *SME open question (Rossano, v0.2): does this refer to the OHRP FAQ index page at https://www.hhs.gov/ohrp/regulations-and-policy/guidance/faq/, or a specific subpart-D FAQ document?*

#### A2.3 — Already resolved (kept for traceability)

Per SME Rossano (v0.2), "Expedited Review Categories" (1998 + updates) was previously listed as OHRP guidance. **Per the SME, this is not OHRP guidance — it represents the actual regulatory categories.** The 46.110 categories list now travels with the pinned 45 CFR 46 corpus rather than `corpus/ohrp_guidance/`.

#### A2.4 — Specific questions for SMEs

1. Which of the three candidates above enter the pinned corpus for v0.1?
2. "Vulnerable Populations" question — is this the OHRP FAQ index page, or a specific subpart-D FAQ document? Provide URL.
3. Any other OHRP guidance documents the IRB office considers canonical?

---

### A3. PHI de-identification policy — RESOLVED (per SME)

**Status:** RESOLVED on 2026-05-28 — SME confirmed **"This will be both"** — Presidio AND LLM-verification ship as production paths. No more open question.

#### A3.1 — Inlined: the current architecture (SME_REVIEW.md §4)

**Stage 1 — Microsoft Presidio (deterministic):** Runs locally. Detects the HIPAA 18 identifiers using built-in recognizers (PERSON, DATE_TIME, LOCATION, US_SSN, EMAIL_ADDRESS, PHONE_NUMBER, URL, IP_ADDRESS, CREDIT_CARD, MEDICAL_LICENSE, US_DRIVER_LICENSE) plus custom recognizers for clinical-trial context (MRN, study-site IDs). Source: https://github.com/microsoft/presidio. spaCy NER backbone (`en_core_web_sm`) for the PERSON recognizer.

**Stage 2 — LLM verification (under BAA — design.md §10 Q4):** Runs the Presidio output through an Anthropic Claude call asking for any remaining identifiers. On malformed output, retries once with a stricter prompt; after a second failure, the document is flagged `needs_human_review` and surfaced in the UI for the analyst.

#### A3.2 — Implication for engineering

- The settings flag `Settings.phi_llm_verification_enabled = True` is the production default.
- The LLM-verification call goes through the multi-provider gateway — provider selection becomes a Privacy office decision (see G5 below).
- Per SME Rossano (v0.3 note): "PHI is rarely submitted with initial applications," so the LLM-verification call fires when PHI is actually present, not on every document.
- No more "SME open question" framing on this; the system ships Presidio + LLM-verification.

---

### A4. Vocabulary discipline — RESOLVED (per SME)

**Status:** RESOLVED on 2026-05-28 — SME confirmed **"Finished"**. The current vocabulary list below is signed off as the canonical enforced/banned terms. No additions or removals.

#### A4.1 — Inlined: current vocabulary (SME_REVIEW.md §3.3 item 5)

**Enforced terms (use these exact words in code, prompts, UI, output):**

- *exempt*
- *expedited*
- *convened* (canonical; "Full Board" / "FB" allowed only as colloquial synonym in analyst-facing copy)
- *minimal risk*
- *greater than minimal risk*
- *more than a minor increment over minimal risk* (Subpart D phrase, per SME Rossano v0.2)
- The seven review-type identifiers: `exempt`, `expedited_other`, `expedited_drug`, `expedited_device`, `convened_other`, `convened_drug`, `convened_device`
- *Reportable New Information* / *RNI* (Huron-aligned umbrella term)

**Banned terms (never use):**

- *no risk* (use *minimal risk*)
- *high risk* (use *greater than minimal risk*)
- *Adverse Event* (alone) — replaced by *RNI*, which captures unanticipated problems + noncompliance + serious adverse events
- *IRB application* meaning HRP-503 — HRP-503 is a **protocol** template, not the IRB application form

**Implementation:** Enforced by code review and (where automatable) by lint rules in prompt files and UI components. The TypeScript compiler enforces the review-type identifiers via discriminated-union types on `<RiskLevel>` and `<DeterminationOutcome>` props (per CLAUDE.md frontend conventions).

#### A4.2 — Implication for engineering

- The 2-tier finding severity rubric (major / minor only; "informational" dropped) is locked in per SME guidance — see A5.
- No further vocabulary edits to UI or prompts without SME consultation.

---

### A5. Severity rubric

**Status:** PARTIAL — per SME Rossano (v0.2): "severity maps to .111 criteria; major if criteria fail, minor otherwise; informational tier dropped"
**Blocks:** R5

#### A5.1 — Inlined: SME guidance from SME_REVIEW.md §5 item 6

> Per SME (Rossano, v0.2): severity should map back to the .111 approval criteria — anything that fails the criteria is major; minor changes that do not affect the criteria can move forward to the convened meeting. The "informational only" tier the engineering draft originally proposed is being dropped pending an example use case from the SMEs.

#### A5.2 — Specific questions to lock in

1. Confirm: **major** = "any finding that fails a .111(a)(1)–(7) or (b) criterion." Yes/no?
2. Confirm: **minor** = "deficiency that does not affect a .111 criterion (moves forward to convened meeting)." Yes/no?
3. Confirm: no third "informational" tier. Yes/no?
4. Per-criterion deviations from the above? (For example: is "equitable selection" handled differently from "risks minimized" in your office's practice?)

---

## B. R3 — Stage 2 Jurisdictional Gates (4 build-days)

### B1. Gate prompt wording sign-off

**Status:** **RESOLVED 2026-06-10** — SME response (Rossano, 06.09.26 MR
edits packet): "Approve all gates." Engineering proceeds with the v1 gate
prompts as framed; per-prompt amendments flow through normal prompt
versioning.
**Blocks:** R3 ship
**Files (will be created in R3 PR):** `src/llm/prompts/jurisdictional_a.py`, `_b.py`, `_c.py` — engineering provides v1 drafts for SMEs to amend

#### B1.1 — Workflow

For each gate, engineering writes a draft prompt the LLM is asked. The SME reads the prompt and answers: "is this the right *question* to ask?"

#### B1.2 — Specific questions per gate

**Gate A — Is it research?** (45 CFR 46.102(l))

The regulation: *"A systematic investigation, including research development, testing, and evaluation, designed to develop or contribute to generalizable knowledge."*

1. Which borderline activities should be called *not research* at this institution?
   - Program evaluation?
   - Quality improvement?
   - Case reports?
   - Public health surveillance?
2. Any institutional-policy carve-outs that differ from the regulatory definition?

**Gate B — Human subjects?** (45 CFR 46.102(e))

The regulation: *"A living individual about whom an investigator (whether professional or student) conducting research: (i) Obtains information or biospecimens through intervention or interaction with the individual, and uses, studies, or analyzes the information or biospecimens; or (ii) Obtains, uses, studies, analyzes, or generates identifiable private information or identifiable biospecimens."*

1. Sensitive secondary-data uses: what counts as "obtaining identifiable private information" under the 2018 Common Rule revision in your office's practice?
2. Specimen-only research: when does it cross into human-subjects?

**Gate C — Institution engaged?** (OHRP "Engagement of Institutions" guidance — see A2)

1. Consortium roles: when is a coordinating site "engaged" vs. just a hub?
2. Subcontracted analyses: data flowed in but no consent at the institution — engaged?
3. Central IRB arrangements: institution gives up IRB review but is an investigator at site — engaged?

---

### B2. Three jurisdictional letter templates

**Status:** **RESOLVED 2026-06-10** — SME response: "Approve all
templates." The three committed drafts (not_research.md, nhsr.md,
not_engaged.md) are SME-validated as v1.
**Blocks:** R3 letter-rendering ship
**Files:** `src/letters/templates/not_research.md`, `nhsr.md`, `not_engaged.md`

#### B2.1 — Inlined: `not_research.md` (draft v1)

> # IRB Determination — Not Research
>
> **Date:** {{ determination_date }}
> **Submission ID:** {{ submission_id }}
> **IRB Number:** {{ irb_number }}
>
> **To:** {{ pi_name }}, {{ pi_address }}
>
> **Re:** {{ study_title }}
>
> Dear {{ pi_name }},
>
> The Institutional Review Board has reviewed the activity described in the above-referenced submission. After careful review of the protocol and supporting materials, the IRB has determined that the proposed activity **does not meet the federal definition of *research*** under 45 CFR 46.102(l).
>
> ## Basis for the Determination
>
> 45 CFR 46.102(l) defines *research* as: *"A systematic investigation, including research development, testing, and evaluation, designed to develop or contribute to generalizable knowledge."*
>
> Both prongs — systematic investigation **and** intent to contribute to generalizable knowledge — must be present for an activity to qualify as research.
>
> {{ rationale }}
>
> ## What This Means
>
> Because this activity does not meet the definition of research, it is **not subject to the requirements of 45 CFR 46** and does not require IRB review or approval. You may proceed with the activity as planned.
>
> If the scope of the activity changes — for example, if you decide later to systematically collect data with the intent to publish or otherwise contribute to generalizable knowledge — please contact the IRB office **before** initiating the new activity.
>
> ## Important Reminders
>
> - This determination addresses **only** the IRB / human-subjects research question. Other regulatory requirements (HIPAA, FERPA, institutional data-use policies, departmental approvals) may still apply.
> - Retain a copy of this letter for your records.
>
> Sincerely,
> {{ analyst_name }}, *on behalf of the Institutional Review Board*

#### B2.2 — Inlined: `nhsr.md` (draft v1)

> # IRB Determination — Not Human Subjects Research (NHSR)
>
> **Date:** {{ determination_date }}
> **Submission ID:** {{ submission_id }}
> **IRB Number:** {{ irb_number }}
>
> **To:** {{ pi_name }}, {{ pi_address }}
> **Re:** {{ study_title }}
>
> Dear {{ pi_name }},
>
> The Institutional Review Board has reviewed the above-referenced submission. While the activity meets the federal definition of *research* under 45 CFR 46.102(l), the IRB has determined that it **does not involve *human subjects*** as defined in 45 CFR 46.102(e). This determination is commonly abbreviated **NHSR**.
>
> ## Basis for the Determination
>
> 45 CFR 46.102(e) defines a *human subject* as a living individual about whom an investigator conducting research (i) obtains information or biospecimens through intervention or interaction and uses/studies/analyzes that information or biospecimens; or (ii) obtains, uses, studies, analyzes, or generates identifiable private information or identifiable biospecimens.
>
> {{ rationale }}
>
> ## What This Means
>
> Because the activity does not involve human subjects, it is **not subject to the requirements of 45 CFR 46** and does not require IRB review or continuing oversight.
>
> This determination is **specific to the protocol as described in the current submission.** If any of the following changes occur, the activity may move into the human-subjects category and require IRB review **before** the change is implemented:
>
> - Investigator-side access to a coding key or any means of re-identifying the data.
> - Addition of identifiable biospecimens or records.
> - Direct interaction or intervention with living individuals.
> - Linkage of currently de-identified data with identifiable sources.
>
> ## Important Reminders
>
> - HIPAA, FERPA, institutional data-use agreements, and other regulatory regimes may still apply.
> - Retain a copy of this letter for your records and for any sponsor or publisher who requires documentation of IRB status.
>
> Sincerely,
> {{ analyst_name }}, *on behalf of the Institutional Review Board*

#### B2.3 — Inlined: `not_engaged.md` (draft v1)

> # IRB Determination — Institution Not Engaged
>
> **Date:** {{ determination_date }}
> **Submission ID:** {{ submission_id }}
> **IRB Number:** {{ irb_number }}
>
> **To:** {{ pi_name }}, {{ pi_address }}
> **Re:** {{ study_title }}
>
> Dear {{ pi_name }},
>
> The Institutional Review Board has reviewed the above-referenced submission. While the activity meets the federal definition of *research* and involves *human subjects*, the IRB has determined that **this institution is not *engaged*** in the human-subjects research under OHRP's "Guidance on Engagement of Institutions in Human Subjects Research."
>
> ## Basis for the Determination
>
> OHRP's engagement guidance provides that an institution is engaged in research when its employees or agents, for the purposes of the research, intervene or interact with living individuals, obtain identifiable private information about them, obtain informed consent, or receive a direct federal HHS award supporting the research.
>
> {{ rationale }}
>
> ## What This Means
>
> Because this institution is not engaged in the research, the IRB at this institution **does not have jurisdiction** over the activity and no IRB approval is required from this institution. The IRB of the engaged institution(s) — typically {{ lead_institution_name }} — remains responsible for human-subjects oversight.
>
> If any of the following changes, the institution's status may shift to *engaged* and IRB review must be obtained:
>
> - Institutional employees begin to interact or intervene with subjects for research purposes.
> - Institutional employees obtain identifiable private information about subjects.
> - Institutional employees obtain informed consent of subjects.
> - This institution begins to receive a direct federal HHS award for the research.
> - The coding key for shared data becomes accessible to institutional investigators.
>
> ## Important Reminders
>
> - This determination addresses **only** the IRB engagement question. Data-use agreements, BAAs, MTAs, and other contractual obligations are governed separately.
> - Retain a copy of this letter for sponsor reporting, journal submissions, and your institutional records.
>
> Sincerely,
> {{ analyst_name }}, *on behalf of the Institutional Review Board*

#### B2.4 — Specific questions per template (all three)

1. **Letterhead** — does the institution have a specific letterhead template the system should use? (Image asset + position?)
2. **Salutation conventions** — "Dear Dr. [Last Name]" vs. "Dear [Full Name]" vs. other?
3. **Regulatory citations** — are the current cited sections enough, or are others expected (e.g., institutional HRPP policy citations)?
4. **Sign-off block** — who signs? IRB chair? IRB office director? What credentials are listed?
5. **Distribution lines** — who else is CC'd by default (department chair, ORA, sponsor)?
6. **Tone / wording edits** anywhere in the draft above?
7. The `{{ rationale }}` slot is LLM-smoothed prose generated from the gate finding. Acceptable, or should it be analyst-authored only?

---

### B3. Override workflow

**Status:** OPEN
**Files:** SME_ROADMAP.md §R3 ask 4 (inlined below)

#### B3.1 — Inlined: the roadmap's framing

> Override workflow. Confirm that "analyst overrides a short-circuit to send to full-board for second opinion" is the right escape hatch.

#### B3.2 — Specific questions

1. Confirm: "analyst overrides a short-circuit decision to send to full-board for a second opinion" is the right escape hatch from gate decisions. Yes/no?
2. Should overrides trigger any specific notification (email to IRB chair, audit-log review, etc.) beyond the existing `audit_events` row?
3. Should the system require a written rationale for any override? Free text? Structured (drop-down of reasons)?

#### B3.3 — Proposed reason-code enums (engineering candidate for Q3's "structured drop-down")

**Added 2026-06-10.** Engineering has shipped a content-free signal subsystem (design.md §21) that records how analysts disposition system suggestions. That subsystem needs the override rationale in the **structured** form from Q3: enum codes can leave the instance in aggregate; free text never can. (A free-text note can still exist locally alongside the code — it stays in the local audit trail and never enters the signal stream.)

The proposed enums live in [`corpus/suggestion_catalog.yaml`](corpus/suggestion_catalog.yaml) — the SME-reviewable registry, marked `# OPEN: SME asks B3` — and are inlined here:

| Reason code | Intended meaning |
|---|---|
| `false_positive` | The suggestion was simply wrong |
| `evidence_insufficient` | Right question, but the cited evidence doesn't support the call |
| `local_policy` | Institutional policy / SOP dictates different handling |
| `duplicate` | Already covered by another finding or decision |
| `analyst_judgment` | Professional judgment; none of the above |

| Disposition action | Intended meaning |
|---|---|
| `accept` | Take the suggestion as-is |
| `modify` | Take it with edits |
| `reject` | Discard it |
| `override` | Reverse a gate short-circuit / classification |
| `needs_clarification` | Punt to the PI or a second opinion |

To keep these verbs from blurring against B3.2 Q1: `override` means reversing a gate short-circuit or classification outcome (the escape hatch B3.2 Q1 asks about), while `needs_clarification` means sending for a second opinion or more information without reversing anything.

Specific questions:

1. Are the five reason codes the right set — should any be split, merged, or renamed? (Renames are cheap now; after pilot data accumulates, a rename requires a catalog version bump.)
2. Are the five disposition actions the right verbs for the analyst controls across gates, triage, findings, and determination?
3. Should the system *require* a reason code on every override, or only on gate-short-circuit overrides?

---

## C. R4 — Stage 3 Triage Classification (4 build-days)

### C1. Validation cases — one per review type 🔴

**Status:** OPEN — must come from the paired-submissions fixture set
**Blocks:** R4 eval suite (not the R4 code itself)

#### C1.1 — Inlined: the 7 review types (from A1.1 above for reference)

`exempt` / `expedited_other` / `expedited_drug` / `expedited_device` / `convened_other` / `convened_drug` / `convened_device`

#### C1.2 — Specific request

For each of the following, provide a real (de-identified) submission the SME would classify into that type, with brief rationale:

- 1 × Exempt
- 1 × Expedited Other (chart review)
- 1 × Expedited Drug
- 1 × Expedited Device
- 1 × Convened Other
- 1 × Convened Drug
- 1 × Convened Device
- 1 × Subpart B trigger
- 1 × Subpart D trigger
- 1 × Hard-call (committee debated) — at least one historical case the SME remembers
- (Optional but ideal) 3–5 more hard-call cases — these become the cases.yaml seed for `evals/triage/`

---

### C2. Drug/device boundary policy

**Status:** **RESOLVED 2026-06-08** for Q1–Q4 — combination products by
FDA primary-mechanism designation; IND-exempt per 21 CFR 312 + FDA
guidance; off-label cleared devices per 21 CFR 812/820; SaMD per FDA
SaMD guidance (answers + reference URLs in the 06.08.26 packet).
**Q5 (carve-outs) WAS NEVER ANSWERED — REOPENED 2026-08-02, see C2.4.**
Encoded in the triage classifier prompt (v2).
**Files:** SME_ROADMAP.md §R4 ask 3 (inlined below)

#### C2.1 — Inlined: the roadmap's framing

> Drug/device boundary cases. Combination products, IND-exempt trials, off-label use of FDA-cleared devices, software-as-a-medical-device — how does the institution want these classified?

#### C2.2 — Specific questions

1. Combination products (drug + device) — which review pathway?
2. IND-exempt drug trials — Expedited Drug or Expedited Other?
3. Off-label use of FDA-cleared devices — Device or Other?
4. Software-as-a-Medical-Device (SaMD) — Device or Other? Threshold by FDA class?
5. Any institutional carve-out rules for specific product categories?

#### C2.4 — Tool-vs-intervention exclusions (2026-08-02) — PENDING RATIFICATION

**Status:** OPEN — engineering has drafted the exclusions; SME sign-off
requested.
**Trigger:** SME report — a test protocol using a **blood pressure cuff** as
a measurement tool was classified `_device`. "Device used as a tool… wrong,
not a device, as it is a normal device."

**Root cause.** The C2 answer packet supplied four **inclusion** rules
(combination products, IND-exempt, off-label, SaMD) and no exclusions —
C2.2 Q5 above asked for carve-outs and was never answered. The v1 prompt
therefore led with "the study **involves** a medical device" and buried the
real qualifier ("under study or used off-label") in a parenthetical. Mere
presence of a cleared device was enough to trigger the device pathway.

**Why it matters more than a label.** `expedited_device` and
`convened_device` require `ifu_user_manual: Y` **and**
`fda_510k_pma_order: Y` in `corpus/document_requirements.yaml`. A
misclassified blood-pressure-cuff study therefore produces two spurious
missing-required-document findings — the analyst is asked to produce a
510(k) clearance order for a blood pressure cuff. `missing_required` then
feeds `suggest_outcome`, which suggests **contingent**. A single triage
misclassification can push an approvable minimal-risk study toward
contingent approval.

**What engineering drafted (prompt v2).** The split now keys on "under
study or used as an intervention" rather than presence, plus an explicit
exclusions block:

- Standard commercially-available equipment used as a **tool**, within its
  cleared labeling, not itself under study → `_other`. Named examples:
  blood pressure cuff, thermometer, pulse oximeter, scale, stethoscope;
  commercial MRI/CT/ultrasound in ordinary clinical mode; standard lab
  analyzers; commercial wearables used only to collect data.
- Parallel drug carve-out: background medications recorded as covariates,
  unaltered standard of care, routine adjuncts (saline flush, topical
  anesthetic for a blood draw) → `_other`.
- Stated test: could the item be swapped for any equivalent commercial
  product without changing the research question? If yes, it is a tool.
- The off-label **inclusion** rule is explicitly preserved, and genuine
  ambiguity must lower confidence rather than default to `_device`.

**Questions for the SME:**

1. Ratify the exclusion list. Is "standard equipment, within its cleared
   labeling, not itself under study" the right boundary as your office
   draws it?
2. Are the named examples right, and are any **missing** that misfire in
   practice? This is the cheapest place to add them.
3. Is the drug carve-out correct — specifically, does a study that records
   subjects' existing medications as covariates ever belong in `_drug` at
   your institution?
4. The swap test ("any equivalent commercial product") is engineering's
   phrasing, not yours. Does it match how you actually decide, or is there
   a better rule of thumb?
5. Boundary case we did not resolve: a **cleared device operated in a
   research or non-clinical mode** (the MRI "research mode" example from
   your own stipulation guidance). We route that to `_device` under the
   off-label rule. Correct?

---

### C3. Subpart D age threshold policy

**Status:** **RESOLVED 2026-06-08** — 17 = Subpart D, 18 = not;
consented as adult at 18th birthday mid-study; child born to enrolled
adult → Subpart D; emancipated/mature minors per state law
(institution-configurable; classifier flags low-confidence). Encoded
in the triage classifier prompt (v1).
**Files:** SME_ROADMAP.md §R4 ask 4 (inlined below)

#### C3.1 — Inlined: the roadmap's framing

> Subpart D age threshold — institution policy on how the system should classify "ages 17–18" or pediatric subgroups in adult studies.

#### C3.2 — Specific questions

1. Ages 17–18 enrolled in an adult study — does the system flag Subpart D applicability?
2. Pediatric subgroups in adult studies — when does Subpart D fire?
3. What does the institution policy say about emancipated minors? Mature-minor doctrine?

---

### C4. Seven-type review taxonomy coverage

**Status:** OPEN
**Files:** SME_REVIEW.md §2.8 + §5 item 9

#### C4.1 — Inlined: the 7 slots

(See A1.1 above for the full table.)

#### C4.2 — Specific questions

1. Are the 7 slots the right shape?
2. Should any pathway be split further? E.g., `convened_other` → `convened_behavioral` / `convened_biospecimens` / `convened_other`?
3. Should any pathway be merged or renamed?

---

## D. R5 — Stage 4 Review Runner (7 build-days)

### D1. Per-check prompt language sign-off

**Status:** **RESOLVED 2026-06-10 (where-to-look) / Q4 STILL OPEN** —
SME response: "Agree with Melissa's additions." Engineering update
(2026-06-14, R5 built): the Melissa-merged "where to look" guidance was
collected (Rossano/Scotti 2026-06-08) and has been **back-ported into
the D1.2 table below** (new "Where to look" column). The 8 §46.111
check prompts + `exempt_eligibility` + `expedited_eligibility` shipped
**v1** from that guidance (`src/llm/prompts/check_*.py`). The D1 Q4
false-positives ask (D1.1 step 4 — "common false positives") was NOT
part of the delivered artifact and **remains OPEN** as prompt-iteration
input: a Q4 answer bumps the affected `PROMPT_VERSION`.
**Blocks:** R5 ship (now shipped at v1; Q4 is a quality-iteration input, not a ship blocker)
**Files (will be created in R5 PR):** `src/llm/prompts/check_*.py` — engineering provides v1 drafts

#### D1.1 — Process

Engineering drafts one prompt per .111(a)(1)–(7) + (b) check. SMEs review each for whether the system asks the *right question*.

For each check, the SME-facing review format is:

1. The regulatory criterion (verbatim from CFR)
2. The engineering-drafted question the LLM is asked
3. SME answer: "When you read a protocol, what *specifically* do you look for that answers this criterion?"
4. SME answer: "What are common false positives — places where the criterion *looks* like it's failing but in fact isn't?"

#### D1.2 — The 8 checks (citation registry from A1.1 above)

The "Where to look" column is the SME-merged guidance (Rossano/Scotti
2026-06-08, verbatim) that the v1 check prompts ship against; it
populates each module's `WHERE_TO_LOOK` slot (`src/llm/prompts/check_*.py`).

| Check ID | Citation | Criterion text (verbatim from registry) | Where to look (SME, Rossano/Scotti 2026-06-08, verbatim) |
|---|---|---|---|
| `risks_minimized` | 46.111(a)(1) | Risks to subjects are minimized by using procedures consistent with sound research design and that do not unnecessarily expose subjects to risk, and by using procedures already being performed for diagnostic or treatment purposes when appropriate. | Protocol sections regarding research procedures, standard of care, and description of subject population (eligibility criteria), drug label, IB, device IFU, etc. |
| `risks_reasonable_to_benefits` | 46.111(a)(2) | Risks to subjects are reasonable in relation to anticipated benefits to subjects, if any, and the importance of the knowledge that may reasonably be expected to result. | Protocol sections regarding risks and benefits (and vulnerable populations). Aims and objectives are also a good place to get information. |
| `equitable_selection` | 46.111(a)(3) | Selection of subjects is equitable, taking into account the purposes of the research and the setting in which it will be conducted. | Protocol sections regarding recruitment, inclusion/exclusion, and sections describing the subject population. |
| `informed_consent` | 46.111(a)(4), 46.116 | Informed consent will be sought from each prospective subject or the subject's legally authorized representative, in accordance with and to the extent required by § 46.116. | The consent document — ensure it includes all required elements. Additionally review the consent section in the protocol. If a waiver or alteration of consent is being sought, ensure it is properly justified. |
| `documentation_of_consent` | 46.111(a)(5), 46.117 | Informed consent will be appropriately documented or appropriately waived in accordance with § 46.117. | Protocol section regarding the consent process. Pay attention to who is obtaining consent and where consent is being obtained (e.g. remote, physical location). Look for waiver criteria, and if present, determine the waiver has been justified. |
| `data_monitoring` | 46.111(a)(6) | When appropriate, the research plan makes adequate provision for monitoring the data collected to ensure the safety of subjects. | The 'data and safety monitoring' section in the protocol, or a similarly titled section. Depends on the overall risk of the study: a minimal-risk chart review has a brief protocol-embedded section; a greater-than-minimal-risk clinical trial often has a standalone document (DSMB charter, DSMP). For certain FDA-regulated studies (IND/IDE/Abbreviated IDE) a clinical monitor must be identified. |
| `privacy_confidentiality` | 46.111(a)(7) | When appropriate, there are adequate provisions to protect the privacy of subjects and to maintain the confidentiality of data. | Privacy and confidentiality sections in the protocol. Ensure 'privacy' refers to people (the setting in which the research/consent process takes place) while 'confidentiality' refers to data (how study records are kept safe and secure). Consider whether a HIPAA Authorization is present/needed. |
| `vulnerable_populations_protections` | 46.111(b) | When some or all of the subjects are likely to be vulnerable to coercion or undue influence, additional safeguards have been included to protect their rights and welfare. | The vulnerable-populations section in the protocol, and the inclusion/exclusion criteria section. If vulnerable populations are included, ensure there is adequate justification for including them. Confirm consent signatures are appropriate (LAR, etc.). |

---

### D2. Document requirements matrix sign-off (84 cells + new candidate rows) 🔴

**Status:** PARTIAL — matrix shipped v0.3; new candidate rows surfaced v0.4.1 from partner-form analysis
**Blocks:** R5 ship
**Files:** `corpus/document_requirements.yaml`, SME_REVIEW.md §12.2

#### D2.1 — Inlined: the current matrix (verbatim YAML)

```yaml
# Y = required for this review type
# M = conditional / "maybe" — required if applicable
# N = not applicable / not required

exempt:
  complete_application: Y
  protocol: M
  consent: M
  hipaa_auth: M
  ib_drug_label: N
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: N
  pharmacy_manual: N
  lab_manual: N
  survey: M
  recruitment_material: M

expedited_other:
  complete_application: Y
  protocol: Y
  consent: M
  hipaa_auth: M
  ib_drug_label: N
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: N
  pharmacy_manual: N
  lab_manual: M
  survey: M
  recruitment_material: M

expedited_drug:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: Y
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: N
  pharmacy_manual: M
  lab_manual: M
  survey: M
  recruitment_material: M

expedited_device:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: N
  ifu_user_manual: Y
  fda_510k_pma_order: Y
  fda_ind_ide_letter: N
  pharmacy_manual: N
  lab_manual: M
  survey: M
  recruitment_material: M

convened_drug:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: Y
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: M
  pharmacy_manual: M
  lab_manual: M
  survey: M
  recruitment_material: M

convened_device:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: N
  ifu_user_manual: Y
  fda_510k_pma_order: M
  fda_ind_ide_letter: M
  pharmacy_manual: M
  lab_manual: M
  survey: M
  recruitment_material: M

convened_other:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: N
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: N
  pharmacy_manual: N
  lab_manual: M
  survey: M
  recruitment_material: M
```

#### D2.2 — Specific questions — cell-by-cell

For each of the 7 review types × 12 document kinds = 84 cells, confirm Y/M/N. Especially the **conditional (M) cells**: what specific trigger makes them required?

#### D2.3 — Specific questions — likely missing rows

(The partner OMH form has explicit upload slots; the matrix doesn't track them. From SME_REVIEW.md §12.2.)

1. **Reliance Request** — track as new row? Or fold into `complete_application` when IRB-of-record is External?
2. **Primary IRB Approval Letter** (for reliance studies) — new row?
3. **Engagement Checklist** (for reliance) — new row?
4. **DSMB / DMC monitoring plan** (when not described in protocol) — new row, or sub-document of `protocol`?
5. **COI Verification Worksheet** (per personnel) — new row?
6. **CV / Resume** (per personnel) — in scope, or out?

#### D2.4 — Specific questions — needs-clarification rows

(Matrix has the row but the OMH form doesn't surface a distinct upload. From SME_REVIEW.md §12.2.)

7. **hipaa_auth** — does NYSPI ever submit HIPAA auth as a separate document, or always combined with consent?
8. **ifu_user_manual** — required as a separate document at NYSPI, or is the device-info section in the form sufficient?
9. **pharmacy_manual** — required for drug studies at NYSPI? If yes, where in the form does it get attached?
10. **lab_manual** — same as pharmacy_manual.
11. **survey** — where do survey instruments get attached at NYSPI? (Form has "Interview/Focus group" as a research procedure but no distinct upload field.)

---

### D3. FDA guidance scope decision (NEW in v0.3)

**Status:** OPEN
**Files:** SME_REVIEW.md §5 item 11 + §7

#### D3.1 — Inlined: SME_REVIEW.md §7 (what's currently out of scope)

> ## 7. What is *not* yet in scope
>
> Listed for clarity (design.md §13):
>
> - 21 CFR Parts 50, 56, 312, 812 (FDA / IND-IDE) — out until human-subjects path is shipped.
> - Continuing review, modifications, reportable events.
> - Subpart B/C/D-specific checklists (only applicability flags ship at MVP).
> - Multi-IRB reliance, COI, CITI verification.
> - PI self-check UI.
> - Multi-institution or multi-IRB tenancy.

#### D3.2 — Specific questions

1. For drug/device review types, do the .111 checks need to pull in 21 CFR Parts 50/56/312/812 citations? Yes/no.
2. If yes: which subset of those sections? (Engineering will add to the pinned corpus.)
3. If no: confirm FDA guidance stays out-of-scope and the system cites only 45 CFR 46 for drug/device studies.

---

### D4. Required-docs gap is advisory at Stage 4 (NEW in v0.5.3) 🔴

**Status:** OPEN — needs SME confirmation
**Blocks:** nothing (R5 shipped with this behavior); this is a policy
sign-off, not a build blocker
**Files:** `src/review/runner.py`, `src/review/decisions.py`

R5 added a deterministic `required_docs` check that runs for **every**
review type (exempt / expedited / convened) alongside the LLM-backed
criteria checks. It compares the attached document kinds against the
SME-owned `corpus/document_requirements.yaml` matrix
(`evaluate_requirements`) and writes a `ReviewCheck` row with one of
`complete` / `missing_required` / `missing_conditional`.

**The design decision the code made (flagged here for sign-off):** a
`missing_required` or `missing_conditional` outcome is **advisory** — it
surfaces to the analyst (the `review.required_docs` signal) but does
**NOT** block review-stage completion. The rationale: the missing
document is surfaced for the analyst's **Stage-5 determination**, which
is itself the human-in-the-loop gate (design.md §3.3 constraint 3). The
review stage can therefore complete (and the determination stage
activate) with a known required-docs gap, leaving the analyst to decide
at Stage 5 whether the gap warrants a contingency / deferral / request
to the PI.

**Question for the SME:** Confirm this policy — that a missing required
document is surfaced at Stage 4 but does NOT, on its own, block the
review from completing (the decision lands at Stage 5). If the SME
prefers a hard block at Stage 4, that is a behavior change to the
completion rule (`review_completion_state`) and a follow-on PR.

---

## E. R6 — Stage 5 Determination + Revisions (4 build-days)

### E1. Three outcome letter templates

**Status:** **RESOLVED 2026-06-10** — SME response: "Approve all
templates." The three committed drafts (approved.md, contingent.md,
deferred_disapproved.md) are SME-validated as v1.
**Blocks:** R6 ship
**Files:** `src/letters/templates/approved.md`, `contingent.md`, `deferred_disapproved.md`

#### E1.1 — Inlined: `approved.md` (draft v1)

> # IRB Determination — Approved
>
> **Date:** {{ determination_date }}
> **Submission ID:** {{ submission_id }}
> **IRB Number:** {{ irb_number }}
>
> **To:** {{ pi_name }}, {{ pi_address }}
> **Re:** {{ study_title }}
>
> Dear {{ pi_name }},
>
> The Institutional Review Board has reviewed and **approved** the above-referenced research. The review was conducted under the **{{ pathway }}** pathway pursuant to 45 CFR 46.
>
> ## Approval Period
>
> This approval is valid through **{{ approval_period_end }}**.
>
> [If continuing_review_due_date present:] A continuing review is due no later than **{{ continuing_review_due_date }}**. You will receive reminder notices prior to that date. Continuing review is the responsibility of the principal investigator; if you do not submit a continuing review on time, IRB approval **will lapse** and all research activities — including data analysis on previously collected data — must stop until approval is reinstated.
>
> ## What Was Approved
>
> The following materials were reviewed and approved as submitted: {{ approved_documents }}
>
> Any modification to the protocol, consent forms, recruitment materials, or any other approved document requires **IRB review and approval before implementation.** Use the institution's amendment process for all changes other than minor administrative corrections.
>
> ## Investigator Responsibilities
>
> As principal investigator, you are responsible for:
>
> - Conducting the research in accordance with the approved protocol.
> - Obtaining and documenting informed consent (where applicable) prior to enrolling each subject.
> - Promptly reporting to the IRB any **unanticipated problems** involving risks to subjects or others, **serious adverse events**, and any new information that may affect the risk/benefit assessment.
> - Submitting any **amendments** for IRB review and approval before implementing changes.
> - Submitting a **continuing review** before the approval period ends.
> - Notifying the IRB when the research is **closed** or completed.
>
> ## Other Regulatory Considerations
>
> This approval addresses only the IRB / human-subjects research requirements under 45 CFR 46. Other regulatory requirements — HIPAA, FDA (where applicable), institutional biosafety, conflict of interest, and sponsor-specific obligations — are governed separately.
>
> Sincerely,
> {{ analyst_name }}, *on behalf of the Institutional Review Board*

#### E1.2 — Inlined: `contingent.md` (draft v1)

> # IRB Determination — Contingent Approval
>
> **Date:** {{ determination_date }}
> **Submission ID:** {{ submission_id }}
> **IRB Number:** {{ irb_number }}
>
> **To:** {{ pi_name }}, {{ pi_address }}
> **Re:** {{ study_title }}
>
> Dear {{ pi_name }},
>
> The Institutional Review Board has reviewed the above-referenced research under the **{{ pathway }}** pathway and has determined that the study is **approvable contingent on satisfactory response** to the stipulations below. Final approval will be issued once the IRB confirms that all stipulations have been adequately addressed.
>
> **You may not begin (or continue, if applicable) any research activity under this study until you receive a final approval letter from the IRB.**
>
> ## Stipulations Requiring Response
>
> The following items must be addressed before final approval is granted:
>
> {{ stipulations }}
>
> ## Submitting Your Response
>
> Please submit your response through the institution's amendment / revision process by **{{ response_due_date }}**. Your response should:
>
> - Address **each** stipulation individually, in the same numbered order as above.
> - Provide revised study documents (protocol, consent form, recruitment materials, etc.) as needed, with changes tracked or otherwise clearly marked.
> - Include a brief cover memo explaining how each stipulation has been resolved.
>
> If you cannot meet a stipulation as written or believe a stipulation rests on an incorrect premise, please contact the IRB office before submitting your response. We are happy to discuss.
>
> ## What Happens Next
>
> When the IRB receives your response, an analyst will review it for adequacy. If the response is satisfactory, the IRB will issue a final **Approval** letter and you may begin (or resume) research activities. If the response is not satisfactory, the IRB may issue additional stipulations or move the submission to a different determination.
>
> Sincerely,
> {{ analyst_name }}, *on behalf of the Institutional Review Board*

#### E1.3 — Inlined: `deferred_disapproved.md` (draft v1)

> # IRB Determination — {{ outcome|title }}
>
> **Date:** {{ determination_date }}
> **Submission ID:** {{ submission_id }}
> **IRB Number:** {{ irb_number }}
>
> **To:** {{ pi_name }}, {{ pi_address }}
> **Re:** {{ study_title }}
>
> Dear {{ pi_name }},
>
> The Institutional Review Board has reviewed the above-referenced research under the **{{ pathway }}** pathway. The IRB has determined that the study is **{{ outcome }}** at this time.
>
> **You may not begin or continue any research activity under this study.** This applies to all enrollment, intervention, data collection, and data analysis on data collected for this study.
>
> ## Basis for the Determination
>
> The IRB's review identified the following concerns:
>
> {{ rationale }}
>
> ## What Happens Next
>
> [If outcome == 'deferred':] This determination is *deferred*, meaning the IRB has not made a final decision and additional information or substantial revision is required before the IRB can complete its review. You may submit a **revised version of the study** addressing the concerns above. Please submit your revised submission by **{{ resubmission_due_date }}**. A deferred determination is not a final disapproval.
>
> [If outcome == 'disapproved':] This determination is *disapproved*, meaning the IRB has concluded that the criteria for approval at 45 CFR 46.111 cannot be satisfied as the study is currently designed. If you believe the IRB's determination is based on a misunderstanding of the protocol or the proposed protections, you may request reconsideration in writing within **{{ reconsideration_window_days }} days** of the date of this letter. You may also submit a **substantively redesigned study** as a new submission.
>
> Sincerely,
> {{ analyst_name }}, *on behalf of the Institutional Review Board*

#### E1.4 — Specific questions per template (same 7 as B2.4 for jurisdictional letters)

1. **Letterhead** — institution-specific letterhead template?
2. **Salutation conventions** — "Dear Dr. [Last Name]" vs. "Dear [Full Name]" vs. other?
3. **Regulatory citations** — current cited sections enough, or others expected?
4. **Sign-off block** — who signs (chair / director)? Credentials listed?
5. **Distribution lines** — CC list?
6. **Tone / wording edits** anywhere in the drafts above?
7. The `{{ rationale }}` slot in `deferred_disapproved.md` is LLM-smoothed prose. Acceptable, or analyst-authored only?

#### E1.5 — Additional questions for the Contingent template

8. **Stipulation listing format** — numbered? Per-criterion sub-headers? Citation per stipulation inline?
9. Should the Contingent letter restate the .111 criteria that drove the stipulations, or just list the stipulations?

---

### E2. Stipulation language conventions

**Status:** OPEN
**Files:** SME_ROADMAP.md §R6 ask 2 (inlined below)

#### E2.1 — Inlined: the roadmap's framing

> Stipulation language conventions. What does a typical stipulation look like — its tone, its specificity, whether it carries a deadline?

#### E2.2 — Specific questions

1. What does a typical stipulation look like? Provide 3–5 historical examples (free text or attached document).
2. Tone — directive ("Revise consent to add X") vs. interrogative ("Clarify whether X is intended")?
3. Specificity — do stipulations cite line numbers in the source document? Reference specific sections of the consent / protocol?
4. Does a stipulation typically carry a deadline ("respond within 30 days"), and if so, does the system surface the deadline or is that institutional policy?

---

### E3. PI revision intake workflow

**Status:** OPEN
**Files:** SME_ROADMAP.md §R6 ask 3 (inlined below)

#### E3.1 — Inlined: the roadmap's framing

> PI revision workflow. When the PI submits revisions, what does that intake actually look like — an email, a portal upload, a smart-form revision? This shapes what `POST /api/revisions` accepts.

#### E3.2 — Specific questions

1. When the PI submits revisions in response to stipulations, what does that intake look like today at NYSPI?
   - Email to IRB office?
   - Portal upload (OneAegis)?
   - Smart-form revision exported back?
2. Per-stipulation response — does the PI's submission map response-to-stipulation 1:1, or are responses bundled into a single document?
3. What format does the analyst expect for `POST /api/revisions` payload? (One document per stipulation? A single document with PI's full response? Both?)

---

## F. R7 — Stage 6 Post-Approval (deferred until after R6)

### F1. RNI subtype taxonomy

**Status:** PARTIAL — umbrella term RNI resolved per Rossano v0.3; subtypes still need sign-off
**Files:** SME_ROADMAP.md §R7 ask 1 (inlined below)

#### F1.1 — Inlined: the roadmap's framing

> RNI subtype taxonomy. The umbrella term is settled; the subtypes the analyst chooses (unanticipated problem / noncompliance / serious adverse event / other) need SME sign-off — including the reporting-checklist content per subtype.

#### F1.2 — Specific questions

1. Confirm the 4 candidate subtypes: `unanticipated_problem`, `noncompliance`, `serious_adverse_event`, `other`. Add/remove?
2. Per subtype, what reporting-checklist items should the analyst see when classifying an RNI as that subtype?
3. Per subtype, what's the institutional reporting deadline (24h / 7d / 30d / other)?

---

### F2. Continuing review lookback

**Status:** OPEN
**Files:** SME_ROADMAP.md §R7 ask 2 (inlined below)

#### F2.1 — Inlined: the roadmap's framing

> Continuing review lookback. What's surfaced in the CR view — findings since last approval, RNI summary, enrollment numbers? What would the analyst expect to see first?

#### F2.2 — Specific questions

1. In the CR view, what's the first thing the analyst expects to see? Findings since last approval? RNI summary? Enrollment numbers? Protocol-deviation summary?
2. Should CR surface drift between the original `approved_against_corpus_version` and the current corpus?

---

### F3. Amendment scope detection

**Status:** OPEN
**Files:** SME_ROADMAP.md §R7 ask 3 (inlined below)

#### F3.1 — Inlined: the roadmap's framing

> Amendment scope detection. How does the system decide which Stage 4 checks to re-run when an amendment lands? SME guidance on common amendment types (consent-only, protocol-design, personnel, recruitment) → check sets.

#### F3.2 — Specific questions

1. For each common amendment type, which Stage 4 checks should re-run?
   - Consent-form amendment → which checks?
   - Protocol-design amendment → which?
   - Personnel-change amendment → which (likely none of the .111 checks)?
   - Recruitment-material amendment → which?
2. Should the system always re-run "risk:benefit" + "informed consent" on every amendment, or only when the affected document type changed?

---

## G. v0.4 Operational Governance (cross-cutting; required before pilot regardless of phase)

### G1. Branding extraction policy 🔴

**Status:** OPEN
**Blocks:** pilot deployment
**Files:** SME_REVIEW.md §11.1 (inlined below)

#### G1.1 — Inlined: what ships today (from SME_REVIEW.md §11.1)

> A setup wizard at `/admin/brand` that takes the institution's website URL, renders the page in a headless browser, scrapes deterministic candidates (favicon, theme-color, Google Fonts links), takes a screenshot for k-means dominant-color sampling, and then calls **Claude vision** with all of that to rank the best primary/secondary/accent colors, the heading and body fonts, the corner-radius language, and the light/dark intent. The analyst confirms each token in Step 3, sees a live preview in Step 4, and clicks Confirm. The server re-runs a **WCAG-AA** contrast check on confirm and refuses any kit with failing tokens (4.5:1 for text, 3:1 for UI).
>
> Kits are versioned + rollback-able. Every extraction creates an immutable `brand_kit_versions` row; the singleton `institution_brand` points to the active one. Logos and font files are stored content-addressed in `{STORAGE_DIR}/brand/{sha256}.{ext}` — same pattern as LLM blobs.

#### G1.2 — Specific questions for SMEs + Privacy

1. Is sending a screenshot of the institution's public homepage to Claude vision acceptable? The screenshot is of a publicly-accessible page; no PHI, no consent forms, no protocols are ever sent. But the vision call (a) goes to Anthropic by default, and (b) audit-logs the URL + the screenshot hash. Confirm that's OK.
2. Which provider account should the vision call run under? (anthropic_direct? bedrock?)
3. Is the analyst-confirm gate before kit activation sufficient (same draft → confirm pattern as letters)?
4. Strict WCAG-AA refusal — right policy, or escape-hatch for institutions whose canonical brand color happens to fail AA?
5. Should `verify-brand-current` (drift check) run on a schedule, or stay analyst-triggered?

---

### G2. OIDC IdP + admin-role provisioning 🔴

**Status:** OPEN
**Blocks:** pilot deployment
**Files:** SME_REVIEW.md §11.2 (inlined below)

#### G2.1 — Inlined: what ships today (from SME_REVIEW.md §11.2)

> Every API route except `/api/healthz` requires a session. OIDC sign-in lands either against the bundled Authentik broker (default) or directly against an institutional IdP (configurable in the admin panel). The `users` table carries `subject_id` (OIDC `sub` — stable identity), `email`, `display_name`, `institution`, and `role ∈ {user, admin}`. Admin role is required for `/api/admin/*` and the branding wizard. `audit_events` is now joined to `users` via a nullable `user_id_fk` column; pre-auth rows keep the legacy string `user_id` field for grep-friendly continuity.

#### G2.2 — Specific questions for IT

1. **Which IdP is canonical?** Authentik bundle for the pilot, or direct to the institutional IdP? Provide OIDC discovery URL.
2. **OIDC claim mapping:**
   - Which claim → `institution`?
   - Which claim → `display_name`?
   - Is `email` stable enough to surface in the audit log?
3. **Admin-role provisioning** — Default is "first sign-in is auto-admin if the users table is empty, every subsequent user is `user`-role." Confirm that's acceptable, or specify the real provisioning flow.
4. **Session lifetime + revocation** — what's the inactivity window? Does sign-out at the IdP revoke the IRB Explorer session? (Today: sessions are JWT-backed with a 12h lifetime; sign-out clears client cookie only.)

---

### G3. Admin panel access

**Status:** OPEN
**Files:** SME_REVIEW.md §11.3 (inlined below)

#### G3.1 — Inlined: what ships today (from SME_REVIEW.md §11.3)

> The admin panel at `/admin` (admin-role only) exposes runtime configuration through a **Fernet-encrypted** settings store (`app_settings` table). Five tabs:
>
> 1. **Auth** — OIDC issuer, client id, secret (sealed), mode toggle.
> 2. **Storage** — local vs S3-compatible backend, bucket, credentials.
> 3. **LLM** — provider + model per call type (de-id verification, jurisdictional gates, branding vision).
> 4. **Retention** — sweep cadence + per-document-kind retention windows.
> 5. **Users** — list, search, role promotion/demotion.
>
> Settings are read through `src/settings/store.py`; no other code touches the table directly. The encryption key (`SETTINGS_ENCRYPTION_KEY`) is required at startup.

#### G3.2 — Specific questions

1. **Who has admin access?** IRB Director? IT Security officer? Both?
2. **Change-control trail** — every settings change writes an `audit_events` row with the prior value (encrypted). Is that sufficient for an audit, or do we need a separate change-log surface for the compliance office?
3. **Tab gating** — should *all* admin-role users see all five tabs, or do we need finer-grained sub-roles (e.g., "auth admin" vs "LLM admin" vs "retention admin")?

---

### G4. Per-document-kind retention windows 🔴

**Status:** OPEN
**Note (2026-06-11, `feat/r4-triage-retention`):** the headline answer
(SME, 2026-06-08: "retain 3 years after the study closes" per OHRP /
45 CFR 46.115(b)) is now **shipped** — the retention sweeper
re-anchors purge clocks on study closure (`studies.closed_at`, set via
`POST /api/studies/{id}/close`; open-study records never purge; orphan
LLM blobs keep an age-based window). Sub-questions 2–5 below
(per-kind windows, tombstone-after-determination, PHI tier, sweep
cadence) remain the open part; defaults are documented in design.md
§18.
**Blocks:** pilot deployment
**Files:** SME_REVIEW.md §11.4 (inlined below)

#### G4.1 — Inlined: what ships today (from SME_REVIEW.md §11.4)

> A scheduled sweeper (`src/retention/sweeper.py`) that deletes the **blob files** for `documents` and `llm_calls` rows whose age exceeds the configured per-kind retention window. The DB rows are **not** deleted — they receive a tombstone (`retention_purged_at` timestamp) so the audit trail survives. Every sweep audit-logs the counts per kind.
>
> Configurable per-kind windows in the admin panel:
>
> - **Document kinds** (12 of them: protocols, consents, etc.) — each has its own retention window.
> - **LLM call blobs** — separate window. Hashes remain in the audit log forever.

#### G4.2 — Specific questions for Privacy + Records Mgmt + SMEs

1. **The actual windows in days, per document kind.** No sensible defaults exist — these need a Records-Management policy. Provide per kind:
   - `complete_application` — ____ days
   - `protocol` — ____ days
   - `consent` — ____ days
   - `hipaa_auth` — ____ days
   - `ib_drug_label` — ____ days
   - `ifu_user_manual` — ____ days
   - `fda_510k_pma_order` — ____ days
   - `fda_ind_ide_letter` — ____ days
   - `pharmacy_manual` — ____ days
   - `lab_manual` — ____ days
   - `survey` — ____ days
   - `recruitment_material` — ____ days
2. **LLM call blob retention window** (separate from documents) — ____ days?
3. **Should tombstoning survive a determination?** A determined submission's documents — keep the blobs for the appeal window? For the full IRB record-retention period? Forever?
4. **PHI vs non-PHI tier** — should de-identified documents stay longer than originals? (Currently treated as one tier.)
5. **Sweeper cadence** — nightly? Weekly? Manually triggered?

---

### G5. BAA-eligible LLM providers 🔴

**Status:** OPEN
**Blocks:** pilot deployment
**Files:** SME_REVIEW.md §11.5 (inlined below)

#### G5.1 — Inlined: what ships today (from SME_REVIEW.md §11.5)

> `src/llm/client.py` now accepts a `provider` argument on every call. Five provider variants supported:
>
> - `anthropic_direct` — Anthropic's API directly.
> - `anthropic_bedrock` — Anthropic via AWS Bedrock (BAA-eligible).
> - `anthropic_vertex` — Anthropic via GCP Vertex (BAA-eligible).
> - `openai_direct` — OpenAI's API directly.
> - `azure_openai` — OpenAI via Azure (BAA-eligible).
>
> Per-call-type provider selection lives in the admin panel's LLM tab, so PHI verification can use a BAA-covered Bedrock endpoint while non-PHI brand extraction uses anthropic_direct. The audit log captures `provider` on every `llm_calls` row.

#### G5.2 — Specific questions for Privacy

1. **Which providers are acceptable under the institution's BAA?** Today's three BAA-eligible variants are `anthropic_bedrock`, `anthropic_vertex`, and `azure_openai`.
2. **Default model per call type** — these are settable per institution. Confirm the defaults aren't silently downgraded.
3. **Should `anthropic_direct` and `openai_direct` be disabled in production**, with only the BAA-eligible variants reachable? (Today the admin can pick any of the five.) — Especially relevant now that A3 confirmed LLM-verification de-id ships in production.

---

### G6. Encrypted settings key custody 🔴

**Status:** OPEN
**Blocks:** pilot deployment
**Files:** SME_REVIEW.md §11.6 (inlined below)

#### G6.1 — Inlined: what ships today (from SME_REVIEW.md §11.6)

> `app_settings` stores per-group config (auth, storage, llm, retention) as Fernet-encrypted JSON. The Fernet key is loaded from `SETTINGS_ENCRYPTION_KEY` at startup. Without the key, the app refuses to start.

#### G6.2 — Specific questions for IT Security

1. **Key custody** — who holds the production key? How is it rotated?
2. **Key escrow** — is there a recovery path if the key is lost? (Today: the answer is "restore from your secrets-manager backup or re-enter the settings from scratch.")
3. **Storage-of-keys policy** — institution's secrets-management service (1Password, HashiCorp Vault, AWS Secrets Manager, GCP Secret Manager)?

---

### G7. Signal consent-clause wording (NEW 2026-06-10) 🔴

**Status:** OPEN
**Blocks:** the first signal export at any pilot site (the export endpoint returns 409 without a recorded consent)
**Files:** design.md §21.7, `src/api/admin/signal.py`, `corpus/suggestion_catalog.yaml`

#### G7.1 — Inlined: what ships today

> The system records, on its own audit log, content-free events about which suggestions it surfaced and how analysts dispositioned them — catalog IDs, enum codes, and counts only; no document text, excerpts, finding prose, or PHI (this is a hard constraint enforced by schema + tests, design.md §3.3 item 9). `POST /api/admin/signal/consent` records data-rights consent (who, when, which clause version) and writes a `signal.consent_recorded` audit event before the consent state persists. `GET /api/admin/signal/export` returns the aggregate bundle — per-suggestion counts and histograms, an opaque instance UUID, corpus/catalog versions, month-coarse dates — and responds 409 unless both the export toggle and the recorded consent are in place. Export is operator-pull only; nothing leaves the instance automatically.

#### G7.2 — Specific questions for SMEs / counsel

1. **Clause wording.** Draft the data-rights consent language presented in the admin panel's Signal tab. The technically accurate framing engineering can stand behind: "content-free — your protocols, determinations, and PHI never leave the instance; here is exactly what is collected" (the export bundle schema is inspectable and enforced in code).
2. **Clause versioning.** The consent record pins a `clause_version`. Who owns bumping it, and does a bump require re-consent before the next export?
3. **Reference rights.** Should reference/citation rights be negotiated in the same clause or kept separate from the data-rights clause?

---

## HV. House Voice — how generated prose reads (cross-cutting; NEW 2026-08-04)

**Why this section exists.** Every piece of prose the system generates —
finding text, stipulation wording, determination rationale, letter body — is
read by an investigator who must act on it, or by an analyst who must sign it.
The founder's requirement is blunt and correct: *"I just want it to sound like
an IRB Analyst, not a tech person."*

That is a **register** problem, and register cannot be fixed after the fact.
It has to be specified where the words are produced. What shipped on
2026-08-04 is a two-layer mechanism:

| Layer | File | Owner | What it does |
|---|---|---|---|
| Register | `src/llm/prompts/house_style.py` | **SME (this section)** | A versioned style block injected into every generative prompt. Shapes how the model writes. |
| Vocabulary floor | `src/style/vocabulary.py` | SME content, engineering mechanism | 25 deterministic rules that **flag** banned terms and tech register after the fact. Never rewrites. |
| Institution addendum | `StyleSettings.institution_addendum` | Local admin | Additive-only local conventions. Cannot delete a base rule. |

**The problem: the register layer is engineering's guess.** The base block was
assembled from the vocabulary rules in CLAUDE.md plus the voice of the six
SME-drafted letter templates. **No practising IRB analyst has read it.** It is
marked `# OPEN: SME asks HV1–HV6` in the source and every line is provisional
until HV1 comes back.

**What "bulletproof" requires**, in dependency order: HV2 (real exemplars) is
the highest-value input and unblocks measurement; HV1 and HV4 make the rules
authoritative; HV3 resolves a live contradiction already in shipped copy; HV5
and HV6 are governance. Without HV2 there is no way to *prove* the register
improved — only to assert it.

---

### HV1. Read the house style block 🔴

**Status:** OPEN
**Blocks:** treating any generated prose as house-accurate; the register metric in the head-to-head eval
**Files:** `src/llm/prompts/house_style.py` (`STYLE_BLOCK`)

#### HV1.1 — What to review

The block is ~40 lines of plain English in one file, split into **Vocabulary**
(terms of art) and **Register** (how to phrase things). Read it as you would
read a new analyst's onboarding memo: *is this what I would tell them?*

#### HV1.2 — Specific questions

1. **Line by line: is anything wrong?** Not merely stylistically different —
   wrong for an IRB office. Mark those; they are the priority.
2. **What is missing?** What would you tell a new analyst about how to write a
   finding that is not in there?
3. **Is anything over-specified?** A rule that is really one analyst's
   preference will make every institution's output sound like this office. Say
   so, and it moves to the institution addendum instead of the base block.
4. **Directness.** The block says to address the investigator directly and
   state what must happen ("Revise the consent form to describe X" over "It is
   recommended that consideration be given to…"). Is that your house register,
   or is your office more deferential?
5. **Tone on deficiencies.** The block says a deficiency is neutral and
   factual — not a failure on the investigator's part, and not softened. Right?

---

### HV2. Prose exemplars — good and bad 🔴

**Status:** OPEN
**Blocks:** register measurement (eval metric #6), any future calibration examples, HV1 verification
**Files:** would seed `evals/head_to_head/` register scoring and `src/llm/prompts/house_style.py`

**This is the single most useful thing you can send us.** A style rule
describes; an exemplar demonstrates. With exemplars we can *measure* whether
generated prose reads right instead of arguing about it.

#### HV2.1 — What we need

1. **5–10 pieces of prose that read exactly right.** De-identified. Any mix of:
   a finding/deficiency paragraph, a stipulation, a determination rationale, a
   paragraph from a real letter. Short is fine — one paragraph each.
2. **3–5 that read wrong**, with one line on *why* each is wrong. These are
   worth as much as the good ones: they name the failure modes.
3. For each, whether it is **house-specific** (this office's habit) or
   **general IRB practice** (any IRB would write it that way). That distinction
   decides whether it belongs in the shipped base block or the local addendum —
   see `docs/strategy/signal-and-moat.md` §1.

#### HV2.2 — What we will do with them

Good exemplars become the register scoring set: generated prose is compared
against them, and "sounds like an IRB analyst" becomes a number that moves
rather than a judgement call. They are **not** pasted into prompts as few-shot
examples without a separate conversation — that is the R6/Wave-4 calibration
mechanism and it carries its own PHI gate.

---

### HV3. "Adverse event" vs. RNI — a live contradiction 🔴

**Status:** OPEN
**Blocks:** removing a recorded exception from the CI gate
**Files:** `src/letters/templates/approved.md`, `tests/style/test_templates_conform.py` (`BASELINE`), `evals/letters/cases.yaml`

#### HV3.1 — The contradiction, concretely

CLAUDE.md and the vocabulary rules ban *Adverse Event* in favour of **RNI**
(Reportable New Information). But the SME-drafted `approved.md` template tells
every PI to report *"unanticipated problems … **serious adverse events** … and
any new information."*

Engineering did **not** edit it — letter copy is yours. It is recorded as a
known exception in two places so CI does not fail, and so this question does
not get lost. **You overrule us here; we just need to know which way.**

#### HV3.2 — Specific questions

1. Does your office use **RNI** as the umbrella reporting category, with
   "adverse event" retired? Or do both terms live side by side?
2. Is there a context where "adverse event" is **correct** and RNI would be
   wrong — an FDA-regulated drug or device study, a sponsor-required safety
   report, an IND annual report?
3. If both are correct in different contexts, the lint rule needs to know how
   to tell them apart. What is the distinguishing signal?
4. The exact sentence in `approved.md`: keep as written, or replace "serious
   adverse events" with RNI language you supply?

---

### HV4. Contested vocabulary — pick a side 🔴

**Status:** OPEN
**Blocks:** rules currently shipped at engineering's guess
**Files:** `src/style/vocabulary.py`

Each of these is currently decided by us. Each is a one-line change once you
answer. Where a rule is **wrong**, it produces false flags on correct prose,
which is the fastest way to make analysts ignore the whole feature.

#### HV4.1 — Specific questions

1. **"subject" vs "participant".** 45 CFR 46 says *subject*; many offices have
   moved to *participant*. Which does NYSPI use in PI-facing letters? Are they
   interchangeable, or is one wrong?
2. **"convened" vs "full board".** The block says the pathway is *convened*.
   Is "full board" acceptable in a letter, or is it internal-only shorthand?
3. **"low risk."** We currently flag it as an error alongside "no risk" and
   "high risk", reasoning that the only categories are minimal / greater than
   minimal. Is that right, or is "low risk" used acceptably in some context?
4. **Naming a deficiency.** Finding? Deficiency? Contingency? Stipulation?
   Which word appears in PI-facing prose, and which are internal?
5. **Voice for the Board.** "The IRB determined", "the Board determined", or
   "we determined"? Is first-person plural ever used to a PI?
6. **Terms that will false-positive.** Our rules are regular expressions over
   natural language; they *will* flag correct prose. Which legitimate IRB
   phrases contain the strings we ban? (For example: does "no risk of bias"
   appear in your methodology discussions? Do you write "high risk population"
   in a subpart-B/C context where it is a clinical term rather than a risk
   determination?)

---

### HV5. Should the lint ever block? 🔴

**Status:** OPEN — shipped advisory-only pending this answer
**Files:** `src/settings/models.py` (`StyleSettings.lint_blocking`, default `False`)

#### HV5.1 — What ships today

Flags appear inline with a suggested replacement. The analyst may apply it or
ignore it. **Nothing is ever rewritten automatically**, because the rules are
regexes over natural language and silently changing an analyst's words to
satisfy a regex is worse than showing a suggestion they can decline.

#### HV5.2 — Specific questions

1. Should a **banned term block letter confirmation** — i.e. an analyst cannot
   issue a letter containing "high risk" without clearing or overriding it?
   Engineering's recommendation is **advisory at pilot**: an analyst blocked by
   a false positive on a letter they need to send today will lose confidence in
   the whole system.
2. If it should ever block, confirm it blocks at **confirmation**, never at
   draft. Letters are drafts until confirmed (hard constraint #6) and drafting
   must stay frictionless.
3. If an analyst overrides a flag, should that override be recorded in the
   audit trail as an explicit act, or is it noise?
4. Is there a subset of rules severe enough to block while the rest stay
   advisory — and if so, which?

---

### HV6. Who owns the institution addendum? 🔴

**Status:** OPEN
**Files:** `src/settings/models.py` (`StyleSettings.institution_addendum`), `src/db/models.py` (`UserRole`)

#### HV6.1 — Why this needs an owner

The addendum is free text that is appended to the style block on **every
generative call**. It is the one local setting that changes how all generated
prose reads. It cannot delete a base rule (the base carries the controlled
vocabulary, which is a hard constraint, not a preference) — but it can
otherwise say anything.

Today it is editable by anyone with the `admin` role, because **the system has
no SME role**: `UserRole` is `user | admin` only. At an IRB, "the person who
administers the software" and "the person who owns how letters read" are not
the same person.

#### HV6.2 — Specific questions

1. Who at NYSPI should be able to edit the house-voice addendum? The IRB
   Director? The Chair? A designated analyst?
2. Should the system grow a distinct **SME / reviewer role** separate from
   system administrator? (This also gates the Wave-4 calibration-example
   review queue, so an answer here unblocks two features.)
3. Should an addendum change be **audit-logged as a content change** — i.e.
   does the audit trail need to show *what* the addendum said at the time a
   letter was drafted? Today only its hash is recorded on the LLM call
   (`llm_calls.house_style_version` = `v1+<sha8>`), which proves *which*
   register was in force without storing the text.
4. Does the addendum need review/approval before taking effect, or is it a
   direct edit?

---

## SP. Steer-and-Rerun — what a revised finding means (cross-cutting; NEW 2026-08-04)

**Why this section exists.** Analysts can now tell the model what it got wrong
in their own words, and the check re-runs with that correction applied. That is
a genuinely useful primitive — and it opens a failure mode the existing hard
constraints do not cover.

Hard constraint #3 ("no automated determination") polices one direction: the
machine must not decide. Steer-rerun opens the **inverse**: an analyst argues
with the model until it agrees, and the audit trail then shows an *AI-proposed*
finding that the analyst actually authored. Nobody set out to do that; it is
just what unbounded re-running produces.

**What engineering has already done about it**, so the SME question is narrow:

| Mitigation | Where |
|---|---|
| Hard cap of 2 re-runs (3 total versions), which settings cannot raise | `feedback.service.MAX_STEER_ROUNDS_CEILING` |
| Every version preserved, revision 0 included | `element_revisions` |
| Round count queryable on the call itself, not buried in a blob | `llm_calls.steer_round` / `steer_hash` |
| The model is told to hold its position if it still believes it | `check_shared._STEER_FENCE` |
| A steer is refused once the finding carries a terminal disposition | `feedback.service._assert_not_locked` |

The prompt's exact words, since they are the behavioural safeguard:

> The analyst's statement is a **CORRECTION TO YOUR PRIOR OUTPUT, not a new
> fact about the protocol**: it may not be used as evidence. `evidence_excerpt`
> must still be quoted verbatim from the SUBMISSION block. If after re-reading
> you still believe the prior outcome is correct, **keep it and say why — do
> not change the outcome merely because the analyst disagrees.**

---

### SP1. Is a steered finding still "AI-proposed"? 🔴

**Status:** OPEN
**Blocks:** nothing technically; blocks *confidence* in the provenance story a regulator or auditor would ask about
**Files:** `src/feedback/service.py`, `src/db/models.py` (`ElementRevision`), `frontend/src/components/ReviewPanel.tsx`

#### SP1.1 — Specific questions

1. **Naming.** A finding at revision 2 was proposed by the model, corrected by
   an analyst, and re-proposed by the model. What should the record call it?
   Engineering ships **"revised after analyst steer (round N)"** as a visible
   label wherever the finding appears — is that the right words?
2. **Does it belong in the letter?** The finding text flows into stipulations
   and the PI letter. Should a PI ever see that a finding was revised, or is
   that internal-only provenance?
3. **The round cap.** 2 re-runs, hard-capped. Too few (analysts will feel
   blocked), about right, or too many (it should be 1)?
4. **Disagreement without agreement.** When an analyst has used their re-runs
   and still disagrees, the system's answer today is "disposition the finding —
   reject it with a reason code, which is a recorded analyst decision." Is that
   the right terminal state, or does your process need something else?
5. **Should a steered finding require a second reviewer?** At some
   institutions, an analyst materially changing a proposed finding is exactly
   the kind of thing a second pair of eyes exists for.

---

## VD. Voice Dictation — what it needs to be bulletproof (cross-cutting; NEW 2026-08-04)

**What shipped.** Analysts can dictate feedback instead of typing it. Speech is
transcribed by a Whisper model running **on the analyst's own machine** (the
`whisper-small-en` ML pack). No audio leaves the instance, and **no audio is
ever written to disk** — the upload goes to a temp file, is transcribed, and is
unlinked unconditionally. A structural test asserts the transcription module
cannot even import the storage layer, and the audit event records
`"audio_persisted": false` as a positive assertion rather than an absence.

**What was deliberately refused:** the browser's built-in Web Speech API.
Safari/WKWebView's implementation is server-backed — it ships the audio to
Apple. An analyst dictating protocol content to a cloud ASR is precisely what
"your data never leaves this machine" forbids, and it would be invisible to the
audit log. When the pack is not installed, the mic button is disabled and says
why. There is no fallback, on purpose.

**What "bulletproof" still needs.** Three of these are policy questions only an
IRB can answer; two are operational.

---

### VD1. Is dictated PHI a different risk than typed PHI? 🔴

**Status:** OPEN
**Blocks:** whether dictation should be on by default at a pilot site
**Files:** `src/feedback/transcribe.py`, `src/settings/models.py` (`FeedbackSettings.dictation_enabled`)

#### VD1.1 — The concern, stated plainly

People say things aloud that they would not type. An analyst dictating "the
Hartley kid's mother called about the consent form" produces a transcript
containing a name and a relationship that the same analyst would probably have
written as "the subject's parent contacted us."

The transcript lands in `element_feedback.feedback_text`, which is
product content that stays on the instance and is purged on the study-closure
clock — the same treatment as `findings.modified_text` and
`determinations.rationale`. It is **not** run through the Presidio
de-identification pipeline, because that pipeline is built for uploaded
documents and would mangle an analyst's shorthand.

#### VD1.2 — Specific questions

1. Is analyst-authored feedback about a submission expected to be PHI-free, or
   is it understood to contain identifiers as a matter of course? (The same
   question applies to today's `modified_text` and `rationale` — dictation just
   makes it more likely.)
2. Should dictated feedback carry a visible reminder before recording ("this is
   stored with the submission record"), or is that noise to a professional user?
3. Should dictation default **on** or **off** at a new install?
4. Does anything change if the transcript will later be proposed as a teaching
   example? (The learning loop already runs a mandatory de-identification gate
   with a hard block on `needs_human_review` before any promotion — but you
   should know that gate exists and confirm it is the right bar.)

---

### VD2. Transcription accuracy on IRB vocabulary 🔴

**Status:** OPEN
**Blocks:** the model-size decision (`small.en` vs `medium.en`)
**Files:** `corpus/ml_packs.yaml` (`whisper-small-en`)

> ### 📌 The one concrete thing worth chasing
>
> **Send us 2–3 minutes of an analyst reading typical feedback aloud. No PHI
> needed — invented cases are fine.**
>
> That is enough to measure word error rate on the vocabulary that actually
> matters — *45 CFR 46.111(a)(4)*, *subpart D*, *RNI*, drug names — and pick
> `small.en` vs `medium.en` **on evidence instead of engineering's guess.**
>
> It is the cheapest high-value item in this entire document: a phone
> recording, sent once, decides a shipping question we currently cannot answer.

#### VD2.1 — Why this needs you specifically

General-purpose speech models are trained on general speech. This vocabulary is
not general: *45 CFR 46.111(a)(4)*, *expedited*, *convened*, *subpart D*,
*RNI*, *DSMB*, *HIPAA authorization*, plus drug and device names. A
mis-transcribed citation is worse than no transcription, because it looks
right.

`small.en` was chosen for size (~60 MB pack, fast on a laptop CPU).
`medium.en` is materially more accurate and materially heavier.

#### VD2.2 — Specific questions

1. Would you send us **2–3 minutes of an analyst reading typical feedback
   aloud** (no PHI — invented cases are fine)? That is enough to measure word
   error rate on the vocabulary that actually matters and decide the model size
   on evidence rather than guess.
2. Which terms would be most damaging to get wrong? We can bias the decoder
   toward a supplied vocabulary list.
3. Do your analysts have accents, speak quickly, or dictate in a shared office
   with background noise? All three change the answer.

---

### VD3. Should the analyst always see the transcript before it is saved?

**Status:** OPEN — shipped as always-shown pending this answer
**Files:** `src/api/feedback.py`, `src/db/models.py` (`InputMode`)

#### VD3.1 — What ships today

The transcript is returned to the analyst and lands in an editable text box.
Nothing is saved until they submit. `InputMode` records `dictated` vs
`dictated_edited`, so the signal stream can report how often transcripts needed
correction — a direct measure of VD2 without carrying any transcript text.

#### VD3.2 — Specific questions

1. Is edit-before-save the right flow, or would analysts prefer speak-and-go
   for speed?
2. Should the fact that a piece of feedback was dictated be visible to other
   analysts reading the record later, or is input method irrelevant once the
   words exist?

---

### VD4. Operational — the two things that will bite at deployment

**Status:** OPEN (engineering-owned mechanism, needs an operational decision)
**Files:** `IRB Explorer.spec`, `entitlements.plist`, `corpus/ml_packs.yaml`

1. **Microphone permission.** The signed app now declares the audio-input
   entitlement and a usage description, and a test enforces both — this was
   found *because* it silently fails in the packaged app while working in
   development. macOS will prompt each analyst once, per machine. Does your IT
   need to pre-approve that via MDM, or is a per-user prompt acceptable?
2. **Pack distribution.** The Whisper pack is ~60 MB and installs from Admin →
   Components, either from a URL with a pinned SHA-256 or from a local archive.
   On a locked-down network, which do you need? A published URL requires us to
   host it; a local archive requires your IT to distribute a file.

---

## KB. Institution Knowledge Base — what this office's own practice may inform (cross-cutting; NEW 2026-08-04)

**What shipped.** An institution can upload its own SOPs, past determinations,
precedent decisions, and board conventions. When a Stage 4 check runs, passages
from those documents can be retrieved and shown to the model alongside the
pinned federal regulation.

**The boundary this is built on**, because everything else follows from it:

| | `corpus/` | `institution_kb` |
|---|---|---|
| What it holds | federal regulation | this office's own practice |
| How it resolves | keyed by section id, pinned | retrieved by similarity |
| Determinism | the same check always sees the same sections | the same check always sees the same *institutional* passages, because retrieval is keyed on the criterion rather than the submission |
| In the prompt | labelled AUTHORITATIVE | labelled "local practice — NOT regulation, NOT evidence" |
| In the UI | citation component | its own component, collapsed, never a citation badge |
| Can be cited | yes | **never** |

Retrieval never touches the regulatory corpus. A retrieved passage cannot reach
a citation field — the check's response schema has no slot for one, and a test
enforces it.

**What is safe to say to a regulator:** every LLM call records the exact
chunks it was given, by id *and content hash*.
`GET /api/admin/llm-calls/{id}/context` resolves them back to text and tells
you whether the text still matches what was sent. If a document was superseded
or edited afterwards, the endpoint says so rather than showing you today's
version and implying it is what the model saw.

---

### KB1. Confirm the stage policy 🔴

**Status:** OPEN — shipped with the restrictive answer; needs your confirmation
**Files:** `src/kb/retrieve.py` (`FORBIDDEN_STAGES`), `src/settings/models.py` (`KBSettings`)

#### KB1.1 — The decision engineering made, and why

Retrieval is **available** at Stage 4 (review checks) and Stage 5 (drafting).
It is **forbidden in code** at Stage 2 (jurisdictional gates) and Stage 3
(triage) — not merely switched off, but refused, so an operator cannot enable
it by editing a setting.

The reason: *"Is this activity research under 45 CFR 46.102(l)?"* is a federal
definition question. Injecting local precedent there is exactly how an
institution's habit becomes a regulatory conclusion. One institution's "program
evaluation is not research" line is another's committee debate, and the
regulation does not change between them.

Stage 4 is different: whether a monitoring plan is *adequate* is a judgement
this office makes routinely, and its own past judgements are legitimately
informative.

#### KB1.2 — Specific questions

1. **Confirm Stage 2 and Stage 3 should never see institutional context.** If
   you disagree, say why — engineering will not relax this without an explicit
   answer, because it is the difference between "this IRB decides consistently"
   and "this IRB decides differently from the regulation".
2. Is Stage 4 the right place, or is even severity calibration something you
   would rather the model not see local precedent for?
3. Stage 5 (drafting letters and stipulations) — does past wording help here, or
   does it risk copying a phrasing that was wrong once and is now permanent?

---

### KB2. What goes in, and who decides 🔴

**Status:** OPEN
**Files:** `src/api/admin/kb.py`, `src/db/models.py` (`KBDocumentKind`)

#### KB2.1 — What ships today

Four kinds plus "other": SOP, past determination, precedent decision, board
convention. **Everything goes through the full de-identification pipeline
regardless of kind** — there is no "SOPs aren't PHI so skip it" shortcut. Past
determinations are unambiguously identity-bearing, SOPs *usually* are not, and
"usually" is how leaks happen. One misclassified upload would put identifiers
into every retrieved prompt for every future submission, permanently and
silently.

A document flagged `needs_human_review` by de-identification is **not chunked**
and therefore never retrievable, until someone clears it.

#### KB2.2 — Specific questions

1. Which documents would you actually put in? Naming the first three or four
   real ones would tell us more than the category list does.
2. **Are past determinations in or out?** They are the most useful content and
   the most identity-bearing. If they go in, the de-identification pass has to
   be good enough that you would be comfortable with the result being shown to
   a model on every future review.
3. Who at NYSPI should be able to upload and retire KB documents? Today it is
   the `admin` role, which is the same person who administers the software —
   the same gap flagged in HV6.
4. **Supersession.** A retired SOP stops being retrieved but is not deleted, so
   a determination made under it is still explained by it. Is that the right
   lifecycle, or do you need retired documents gone entirely?
5. **Retention.** KB documents are institution assets with no study closure to
   anchor to, so the retention sweeper deliberately ignores them — manual
   delete only. Confirm that is right, or tell us what clock they should be on.

---

### KB3. How much should an analyst see of what the model saw?

**Status:** OPEN — shipped conservative
**Files:** `frontend/src/components/` (KB context disclosure)

#### KB3.1 — The line engineering is trying to hold

`docs/strategy/signal-and-moat.md` §6 puts it sharply: *"any feature that
nudges an analyst toward 'the cohort approves these' before their own review
crosses the line the whole product stands on."*

So: an analyst **may inspect** the institutional passages a check was given
(that is auditability), but the UI **never** presents them as a recommendation
(that would be anchoring). The distinction is real — showing the model's
*inputs* is transparency; showing aggregate *outcomes* is influence. The KB
disclosure is collapsed by default and never auto-opens.

#### KB3.2 — Specific questions

1. Is "collapsed, inspectable, never summarised as a recommendation" the right
   posture, or should analysts see the institutional context up front as a
   normal part of reviewing?
2. Would it help or hurt for a finding to note that institutional precedent
   informed it?
3. If an analyst disagrees with a retrieved passage — the SOP is out of date,
   say — what should happen? Today they can give feedback on the check
   (§SP), but nothing routes that back to the KB document itself.

---

## LL. The Learning Loop — what the system is taught (cross-cutting; NEW 2026-08-04)

**What shipped.** When an analyst corrects the model (§SP), that correction can
be proposed as a *calibration example*. A reviewer approves or rejects it.
Approved examples are frozen into a versioned block that is injected into every
future prompt for that check.

```
analyst feedback  →  candidate (review queue)  →  published example set  →  every future prompt
     explicit            explicit                       explicit
```

**Nothing is automatic at any step.** The analyst opts in with a checkbox that
defaults off; a reviewer approves; publishing is a third act. Auto-drafting a
candidate from every piece of feedback would create a queue nobody reads, and a
queue nobody reads is where a PHI-bearing correction eventually gets approved
because it was item 400.

**The gate that matters.** Promotion is the single point where prose written
about ONE submission enters EVERY future prompt. Analyst feedback is *not*
de-identified when written — the analyst typed or dictated it, possibly quoting
the protocol. So approval runs it through the same Presidio + LLM verification
pipeline uploaded documents go through, **stores the redacted text rather than
what was typed**, and **refuses outright** if verification is inconclusive. A
maybe is a no. A refusal is itself audit-logged.

**The line this must not cross.** `docs/strategy/signal-and-moat.md` §6: *"any
feature that nudges an analyst toward 'the cohort approves these' before their
own review crosses the line the whole product stands on."* Calibration examples
are inputs to the **model**. They are never shown to an analyst as a
recommendation, and no cohort or benchmark figure appears in any review screen.
A test enforces that no analyst-facing component even calls those endpoints.

---

### LL1. Are calibration examples something this office wants at all? 🔴

**Status:** OPEN — shipped switched off (no candidates exist until someone proposes one)
**Files:** `src/learning/`, `src/llm/prompts/check_shared.py` (`institution_examples` slot)

#### LL1.1 — The honest framing

This mechanism makes the system learn *your office's* calibration — what you
consider a genuine deficiency versus a false positive. That is valuable and it
is also a commitment: an approved example shapes every future review of that
check until someone retires it.

There is a real argument against. A published example is a standing instruction
derived from one case. If the case was unusual, or the reviewer who approved it
was wrong, the error is now systematic rather than isolated — and it is much
harder to notice than a single bad finding, because it never appears on screen.

#### LL1.2 — Specific questions

1. Do you want this at all, or would you rather corrections stayed per-case and
   the prompts stayed the same for everyone?
2. If yes: should an example expire, or require periodic re-confirmation? Right
   now a published set stands until replaced.
3. How many examples per check is sensible before they start crowding out the
   regulation itself? Engineering has set no limit and has no basis to.
4. Should a published set be reviewable by someone who did *not* approve its
   candidates?

---

### LL2. Who is the reviewer? 🔴

**Status:** OPEN — gated on `admin` as a stopgap
**Files:** `src/api/admin/learning.py`, `src/db/models.py` (`UserRole`)

`UserRole` is `user | admin`. **There is no SME role.** So today the person who
administers the software is also the person who decides what the model is
taught, and those are not the same person at an IRB.

This is the third feature to hit the same gap (HV6 for the house-voice
addendum, KB2 for knowledge-base uploads, LL2 here). One answer unblocks all
three.

#### LL2.1 — Specific questions

1. Who should approve a calibration example — the IRB Director, the Chair, a
   designated senior analyst?
2. Should the system grow a distinct **reviewer role** separate from system
   administrator? Engineering recommends yes, and would rather build it once
   for all three surfaces than three times.
3. May an analyst approve their *own* proposed example, or must it be a
   different person? (Engineering has not enforced a separation, because
   guessing at your staffing would be worse than leaving it open.)

---

### LL3. Does D1 Q4 still need answering? (Yes — confirming why) 🔴

**Status:** OPEN — D1 Q4 remains open and this mechanism must not close it
**Files:** all ten `src/llm/prompts/check_*.py`

Every check prompt now carries a note distinguishing two things that look
similar:

| | D1 Q4 | This mechanism |
|---|---|---|
| What | false-positive guidance in the prompt itself | local calibration examples |
| Layer | **(b) portable** — ships to every institution | **(a) local** — never leaves |
| How it lands | a `PROMPT_VERSION` bump | a published example set |
| Who benefits | everyone | this office |

If every institution independently reinvents false-positive guidance through
the example mechanism, **the shipped product never improves** and D1 Q4 quietly
dies unanswered. The mechanism is a supplement, not a substitute. A test
asserts the note stays in the prompt modules.

#### LL3.1 — Specific question

1. Confirm D1 Q4 is still wanted as a portable answer. If your false-positive
   guidance is genuinely institution-specific, say so — then D1 Q4 closes as
   "local only" and we stop tracking it as a shipping blocker.

---

### LL4. The signal export grew, so the consent clause must too 🔴

**Status:** OPEN — pinned to clause version **v2**; the v2 clause TEXT does not exist yet
**Files:** `src/telemetry/export.py`, `tests/telemetry/test_export.py`, and G7

The content-free export bundle gained four fields, all aggregate counts:

- `feedback_count` — how often analysts gave feedback on this suggestion
- `steer_count` — how often they asked the model to reconsider
- `steer_round_counts` — how many rounds it took
- `input_mode_counts` — typed vs dictated vs dictated-then-edited

These are the most valuable signal the product produces and they carry no
protocol content: *"on `review.check.data_monitoring`, 41% of surfaced findings
receive an analyst steer, versus a 6% cohort median."* That says a great deal
about the check and nothing about any study.

**But adding fields changes what the operator consented to.** The bundle's
field set is now pinned to the clause version by a test, so a future field
cannot ship without someone re-reading the clause. That makes G7 concrete:
the v2 clause text has to describe these four fields.

#### LL4.1 — Specific questions (SMEs + counsel)

1. Draft the v2 clause text covering the four new fields.
2. Does a clause bump require **re-consent** before the next export, or does
   the recorded consent carry forward? Engineering has not decided this; the
   version is recorded either way.
3. `input_mode_counts` reveals how often analysts dictate and how often they
   then edit the transcript. That is a genuine quality measure (it answers
   VD2 without a recording) — but it is also, faintly, a measure of how
   analysts work. Is that acceptable to include?

---

## UI. The Redesigned Console — say whether it works (cross-cutting; NEW 2026-08-04)

**This section is different from the rest of the document.** Everywhere else
asks you to supply regulatory knowledge. This one asks you to look at
screenshots and say whether the thing is usable — which is a judgement only
someone who reviews protocols all day can make.

Screenshots are real captures of the running application with demo data, taken
at 1440×950. Both themes, because the app now has both. The study is invented.

---

### UI0. First impression — splash and sign-in

**Status:** OPEN
**Files:** `docs/ui/00-landing-{light,dark}.png`, `docs/ui/00-signin-{light,dark}.png`

![Landing page](docs/ui/00-landing-light.png)

![Sign-in](docs/ui/00-signin-dark.png)

The background pattern is a **guilloché** — the engraved interference pattern
used on banknotes, share certificates, and diplomas. It is the visual language
of documents that have to be trusted and cannot be casually reproduced. On the
sign-in screen it draws itself in, the way a rose engine cuts one, then turns
once every two minutes.

It is generated in the browser rather than being a photograph, because the
desktop build runs offline and a hero image fetched from a CDN would 404 inside
the shipped application.

#### UI0.1 — Specific questions

1. Does this look like something a psychiatric research institute would put in
   front of its IRB office, or does it look like a startup?
2. The headline is *"Pre-review that shows its working."* Is that the right
   claim to lead with? The alternative is leading with time saved, which is
   true but is what every vendor says.
3. The three guarantees on the page are the actual hard constraints in the
   code. Are they the three you would want a sceptical board member to read?
4. Do you need a sign-in screen at all, or will this run single-user on a
   desktop where it is friction?

---

### UI1. The review screen — the one that matters 🔴

**Status:** OPEN
**Files:** `docs/ui/02-study-light.png`, `docs/ui/02-study-dark.png`

This is where an analyst spends their day. Everything else on this list is
secondary to whether this screen works.

![Study review screen, light theme](docs/ui/02-study-light.png)

<details>
<summary>Same screen, dark theme</summary>

![Study review screen, dark theme](docs/ui/02-study-dark.png)

</details>

#### UI1.1 — What you are looking at

The finding is set the way an **annotated statute** is set: a narrow left
column carrying the citation, the outcome, and the confidence, then a hairline
rule, then the claim and the verbatim quote it rests on.

```
 §46.110      │  Expedited eligibility
 ─────────────┼──────────────────────────────────────────────
 Fail (major) │  The withdrawal statement establishes the right
 high conf    │  to withdraw but is silent on the disposition
 v2           │  of data already collected.
              │
              │  ▍ "Taking part is voluntary. You may withdraw
              │     at any time without giving a reason."
```

That gutter is also where provenance appears as the AI features are switched
on — whether institutional context informed the finding, whether an analyst
steered it and how many times. It is a place for those things to live rather
than a decoration.

#### UI1.2 — Specific questions

1. **Is the citation-beside-the-claim layout right**, or would you rather have
   the finding text lead and the citation sit underneath, as most systems do?
2. **Is the evidence quote prominent enough?** It is the thing that makes a
   finding checkable, and right now it is quiet — indented, italic, grey.
3. The disposition buttons (Accept / Modify / Reject / Needs PI clarification)
   sit inside the finding. Right place, or should they be one decision bar for
   the whole review?
4. **Is anything missing that you need on screen to disposition a finding?**
   Today you would open the source document separately.
5. Six stages across the top with ticks and "pending" — useful, or noise once
   you know the workflow?

---

### UI2. Density — is this too airy for a working day?

**Status:** OPEN
**Files:** `docs/ui/01-dashboard-light.png`

![Studies list](docs/ui/01-dashboard-light.png)

Engineering has erred toward space and legibility. That is the right default
for a regulatory tool a new analyst has to learn — and it is the wrong default
if you are working through fifteen submissions before lunch and want more on
screen at once.

We genuinely do not know which you are. It is a two-hour change either way,
and much cheaper to make now than after you have used it for six months.

#### UI2.1 — Specific questions

1. Too airy, about right, or too dense?
2. Would a compact mode earn its keep, or is one well-chosen density better
   than two mediocre ones?
3. The studies list shows title, PI, id, document count, date, status, stage.
   What is missing, and what would you drop?

---

### UI3. Dark mode — will anyone use it?

**Status:** OPEN — shipped, following the OS by default
**Files:** `docs/ui/01-dashboard-dark.png`, `docs/ui/03-admin-dark.png`

![Dark theme](docs/ui/01-dashboard-dark.png)

Built because reading 40-page protocols on a bright white screen is tiring, and
analysts do that for hours.

**One caveat you should know about**: the brand-kit wizard checks colour
contrast against the *light* palette. An institution's brand colour is carried
through into dark mode without being re-verified. If dark mode matters to you,
that check needs extending; if nobody will use it, it does not.

#### UI3.1 — Specific questions

1. Would your analysts use it?
2. Should it follow the operating system, or is a per-user setting expected?
3. Does an IRB office have a house expectation about screenshots in records —
   would a dark-theme screenshot in a file look wrong?

---

### UI4. The two defects these screenshots already caught

Worth recording, because it argues for doing this again rather than trusting
prose descriptions of a UI.

Taking the first screenshots exposed two things no test had:

1. **`Citation: 45_CFR_46.110`** was shown to the analyst. That is the internal
   lookup key for the corpus file, not a citation. It now reads `§46.110`. The
   same class of bug was caught in letters last week by the golden files.
2. **Document completeness rendered a Python list literal:**
   `missing_required=['complete_application']; missing_conditional=['lab_manual', 'survey', 'recruitment_material']`.
   It now reads: *"Missing required: complete application. May be required
   depending on the study: lab manual, survey and recruitment material.
   Advisory — this does not block the review."*

Both were visible in one screenshot and invisible in the test suite, because
tests assert what a value *is*, not what it *looks like to a person*.

#### UI4.1 — Specific question

1. **Is the new document-completeness wording right?** It is engineering's
   phrasing of a regulatory statement, which is exactly the kind of thing §HV
   exists to stop us doing alone.

---

### UI5. What has NOT been designed yet

Stated plainly so it is not mistaken for an oversight:

- **No print or PDF stylesheet.** A determination letter exports as a PDF
  through the letter generator, but the review screen itself prints badly. If
  analysts print for a convened meeting, say so — it is a real gap.
- **No keyboard shortcuts.** Everything is reachable by tab and the focus ring
  is visible, but there is no "next finding" key. Worth it?
- **No bulk actions.** Findings are dispositioned one at a time, deliberately —
  hard constraint #3 makes each one a recorded human decision. If accepting
  eight clean findings at once is the normal case, that tension needs an SME
  answer rather than an engineering one.
- **Text size is adjustable** (the `A- 100% A+` control in the top bar), which
  scales the type without scaling the chrome. Browser zoom makes everything
  bigger; this fits more readable text on screen. Worth having, or clutter?
- **No mobile layout beyond "it does not break."** The nav collapses and the
  margin rule stacks. Nobody should review a protocol on a phone, but nothing
  stops them looking.

---

## H. R8 — Deploy (after R6/R7)

### H1. Hosting decision

**Status:** OPEN
**Files:** design.md §10 Q5 (inlined below)

#### H1.1 — Inlined: design.md §10 framing

> **Hosting environment.** Cloud, on-prem, hybrid. Affects auth, storage, and LLM provider choice.

#### H1.2 — Specific questions

1. Cloud, on-prem, or hybrid? Affects auth, storage, LLM-provider BAA path.
2. If cloud — which provider (AWS / GCP / Azure / other)?
3. If on-prem — Kubernetes? Docker compose on a VM? Other?

---

### H2. Privacy office sign-off on de-id flow

**Status:** PARTIAL — see A3 (architecture is "both Presidio + LLM-verification" per SME); Privacy office still needs to ratify the LLM call provider
**Files:** design.md §10 Q4 + SME_REVIEW.md §4 + A3 above

#### H2.1 — Specific questions

1. A3 confirmed the architecture is Presidio + LLM-verification. Privacy office needs to ratify: which BAA-eligible provider runs the LLM-verification call? (Cross-reference G5.)
2. Any required compensating controls (audit-log review cadence, automated PHI-leak detection, etc.) before the LLM-verification ships to production?

---

## I. Resolved (kept for traceability)

- **Post-approval event taxonomy** → CR / Amendment / RNI per Rossano v0.3 (replaces "Adverse Event")
- **Severity rubric tiers** → 2-tier (major/minor); informational dropped per Rossano v0.2
- **PHI de-id approach** → **RESOLVED 2026-05-28**: ship **both** Presidio and LLM-verification paths (see A3)
- **Vocabulary discipline** → **RESOLVED 2026-05-28**: current vocabulary list locked in, no additions/removals (see A4)
- **Partner IRB application form** → OneAegis xForm export received 2026-05-25 (PR #9), see §12 of SME_REVIEW.md
- **eIRB export format** → OneAegis xForm PDF (same drop as above)
- **"Expedited Review Categories"** → not OHRP guidance per Rossano v0.2 — it represents the actual regulatory categories; lives under `corpus/cfr_45_46/` not `corpus/ohrp_guidance/`

---

## Suggested SME review order (rate-limiter view)

If SME time is the bottleneck (it usually is), do these first since they unblock the most engineering:

**Two items cost almost nothing and are worth doing before anything else on
this list** — both replace an engineering guess with evidence:

- **VD2** — record 2–3 minutes of an analyst reading typical feedback aloud
  (no PHI; invented cases are fine). Decides `small.en` vs `medium.en` for
  dictation on measured word error rate over *45 CFR 46.111(a)(4)*, *subpart
  D*, *RNI*, and drug names. A phone recording, sent once.
- **HV2** — 5–10 short pieces of prose that read right, 3–5 that read wrong.
  Turns "sounds like an IRB analyst" from a judgement call into something
  measurable, and it is what the house-voice block should have been built from
  in the first place.

Then, in dependency order:

1. **A2** (OHRP scope) — blocks R3. (**A1**, the 16 checks + citations, was resolved 2026-06-08 and no longer blocks.)
2. **B1** + **B2** (gate prompts + 3 jurisdictional letters) — engineering needs v1 drafts back to ship R3
3. **G4** (retention windows), **G5** (BAA providers), **G6** (key custody) — pilot-deployment blockers; need Privacy/IT lead time
4. **D2** (matrix + new candidate rows) — engineering can ship R5 against a v1 matrix and iterate
5. **D1** (per-check prompts) — same; engineering ships v1, SMEs iterate
6. **C1** (validation cases per review type) — needed to validate R4 outputs but not to ship R4 code
7. **E1** + **E2** (outcome letters + stipulation conventions) — needed for R6 ship
8. **F1**–**F3** — deferrable until after R6

---

## Self-containment notes

- Every link in this document points to a repo file path for engineering reference; the substantive text from each linked source is inlined here so the SME never needs to open the source file.
- This is the **running consolidated view**. The source-of-truth SME packets (SME_REVIEW.md, SME_ROADMAP.md, design.md) live in the repo and remain canonical. Bumps to those packets supersede entries here — when that happens, re-sync this document.
- The two RESOLVED items added 2026-05-28 (A3 PHI, A4 vocabulary) should be back-ported into SME_REVIEW.md proper in the next doc-sync PR.
