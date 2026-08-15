# v0.3 Design Spec — Study as the Input

**Date:** 2026-05-19
**Author:** Engineering (with SME input from Rossano)
**Status:** Draft, awaiting user approval before plan-writing
**Scope:** Data model + intake UX + API + corpus matrix. Stages 2–6 logic unchanged.
**Related docs:** [design.md](../../../design.md), [CLAUDE.md](../../../CLAUDE.md).
(This spec predates the close of the SME review cycle on 2026-08-15; the
review packet and roadmap it referenced were removed with that cycle.)

## Motivation

The current top-level entity is `Submission`, created by a single-file upload form. This conflates three IRB concepts that should be distinct:

1. The **research project** itself (one PI, one title, one body of work).
2. Each **filing event** against that project over time (initial, amendment, continuing review, RNI).
3. The **documents** attached to a given filing event.

The design has already drifted toward the right shape — `design.md §2.6` mentions `parent_submission_id` as the linkage for post-approval events to "the parent study" — but the schema never named the parent. This spec names it.

Two additional v0.3 changes ride along because they touch the same intake surface:

- Stage 3 triage expands from 3 pathways to **7 review types** (driven by the SME's document-requirements spreadsheet, which keys requirements off seven types: Exempt; Expedited Other/Drug/Device; Convened Other/Drug/Device).
- The matrix itself becomes a committed corpus file (`corpus/document_requirements.yaml`) that Stage 4 will consume in Phase R5.

## Out of scope

- Stage 4 required-documents check **logic** — only the data file ships in this spec; the check fires in R5.
- Drug/device sub-pathway detection at Stage 3 — only the enum widens; the classifier change ships in R4.
- Amendment / Continuing Review / RNI workflows — schema supports them; UI / logic in R7.
- Field extraction from the IRB application form — still blocked on the partner's form (design.md §10 Q1).
- Frontend test infrastructure — separate spec.

## Section 1 — Domain model

Three tables in a parent → child chain. **Bold** fields are new in v0.3.

### 1.1 `studies` (NEW)

| Column | Type | Notes |
|--------|------|-------|
| `id` | String(36), PK | uuid4 |
| `title` | String(255), not null | analyst-entered |
| `pi_name` | String(255), not null | analyst-entered |
| `description` | Text, nullable | optional 1–2 sentence summary |
| `status` | String(16), not null, default `draft` | vocab: `draft` \| `active` \| `closed` |
| `created_at` | DateTime, default now | |
| `updated_at` | DateTime, default now, on-update now | bumped on any column change |

Relationship: `studies.id` ← `submissions.study_id` (one-to-many, cascade delete).

### 1.2 `submissions` (modified — existing table, additive changes)

New columns:

| Column | Type | Notes |
|--------|------|-------|
| `study_id` | String(36), FK→studies.id, not null, indexed | populated by migration backfill; see §4 |
| `kind` | String(24), not null, default `initial` | vocab: `initial` \| `modification` \| `continuing_review` \| `rni` |
| `parent_submission_id` | String(36), FK→submissions.id, nullable, indexed | for amendment/CR/RNI to point at the initial; null on initial |
| `submitted_at` | DateTime, nullable | set when analyst clicks "Submit for review"; null while drafting |

Removed columns: none. Existing columns (`status`, `triage_classification`, `triage_confirmed_at`, `corpus_version`, `analyst_id`, `created_at`) keep their semantics.

CHECK constraint: `kind IN ('initial', 'modification', 'continuing_review', 'rni')`. No constraint on `triage_classification` (still String(32), see §1.4 for vocab).

### 1.3 `documents` (modified — kind enum widens; structure unchanged)

Enum widens from `{protocol, application, attachment}` to thirteen kinds:

```
complete_application, protocol, consent, hipaa_auth,
ib_drug_label, ifu_user_manual, fda_510k_pma_order, fda_ind_ide_letter,
pharmacy_manual, lab_manual, survey, recruitment_material,
other
```

Migration rename: `application` → `complete_application` (semantic equivalent); `attachment` → `other` (semantic equivalent); `protocol` stays. Existing data is migrated in §4.

`Document.submission_id` semantics unchanged: a document belongs to exactly one Submission. With multi-submission lifecycle on the horizon, Documents are per-Submission, not per-Study (an amendment that adds a consent form gets its own Document rows on the amendment Submission, not on the initial).

### 1.4 Vocabulary

Per [CLAUDE.md hard constraint 5](../../../CLAUDE.md): the TypeScript compiler enforces vocabulary at the component layer via openapi-generated string-literal unions; backend enforces via Pydantic enums.

New canonical values introduced by this spec:

| Field | Values |
|-------|--------|
| `Study.status` | `draft`, `active`, `closed` |
| `Submission.kind` | `initial`, `modification`, `continuing_review`, `rni` |
| `Submission.triage_classification` | (widened, this spec only declares the vocab) `exempt`, `expedited_other`, `expedited_drug`, `expedited_device`, `convened_other`, `convened_drug`, `convened_device` |
| `Document.kind` | the thirteen values above |

Banned synonyms: `full_board` / `FB` (use `convened_*`), `adverse_event` as a Submission kind (use `rni`), `pending` / `open` for Study status (use `draft`).

### 1.5 Stages

`submission_stages` is unchanged. Per CLAUDE.md "every PR should reinforce" the applicability model, stages remain per-Submission, not per-Study. A draft Study with no `submitted_at` on its Initial Submission still has Stage 1 in `applicable` and Stages 2–6 in `pending`. "Submit for review" transitions Stage 1 → `applicable, completed` and Stage 2 → `applicable, pending`.

## Section 2 — Intake flow & UI

### 2.1 Routes

```
/                          Dashboard — list of Studies
/studies/new               "New Study" form (title + PI + description)
/studies/:id               Study workspace (works in both draft and active states)
```

The old `/submissions/:id` route is **removed**. Stage panels load by submission_id internally, but their route shell is now `/studies/:id` — the workspace component fetches the Study, picks the current Submission (initial while drafting, or the most recent active filing), and renders the appropriate stage panels.

### 2.2 Dashboard (`DashboardPage.tsx`)

Replaces the existing single-file upload form. Two regions:

- **Header + "New Study" button** routing to `/studies/new`.
- **Studies table** — newest first; columns: title, PI, status pill (`Draft` / `Active` / `Closed`), document count, current stage, created date. Row click → `/studies/:id`. Refreshes every 5s (existing pattern via TanStack Query).

Empty state: "No studies yet. Click *New Study* to begin." (no other CTAs.)

### 2.3 New Study form (`/studies/new`)

Minimal form, three fields:

- **Title** (required, max 255 chars)
- **PI name** (required, max 255 chars)
- **Description** (optional, max ~500 chars, textarea)

Submit creates the Study row + the Initial Submission row + initializes `submission_stages` (Stage 1 `applicable, pending`; 2–6 `pending`). Returns the Study; client navigates to `/studies/:id`.

### 2.4 Study workspace (`/studies/:id`)

Single-page layout, three sections stacked:

**A. Header.**
- Title, PI, description, status pill.
- "Edit details" pencil that opens a modal letting the analyst fix title/PI/description while the Study is in `draft`. Edits are blocked once status is `active`. (Editing on an active Study is a future amendment-shaped workflow.)

**B. Documents panel** (replaces the current `IntakePanel`).
- File drop-zone + manual picker at top.
- Each upload kicks off `parse_and_deidentify` as a background task — same path as today.
- Per-document row shows: filename, kind (dropdown for re-tagging), parse status pill, de-id status pill, span counts when complete, error states when failed.
- The "Kind" dropdown shows the 13 values grouped:
  - **Core:** Complete Application, Protocol, Consent, HIPAA Authorization
  - **Drug:** IB / Drug Label, Pharmacy Manual, IND/IDE FDA Letter
  - **Device:** IFU / User Manual, 510(k)/PMA Order
  - **Study-specific:** Lab Manual, Survey, Recruitment Material
  - **Other**
- Adding documents is **gated** by `Study.status === 'draft'`. On active studies, the panel is read-only.

**C. Submit-for-review action** (visible only while `draft`).
- Big primary button: "Submit for review."
- Enabled only when at least one Document on the Initial Submission has `parse_status='done'` AND `deid_status ∈ {'done','needs_human_review'}`. Other documents may still be parsing — the analyst can submit with partials and the workflow proceeds; in-flight docs continue to land.
- Click → API call → study transitions `draft→active`, Initial Submission `submitted_at` set, Stage 1 completed, Stage 2 activated. Page re-renders with stage panels.

**D. Stage panels** (visible only while `active`).
- `StageStepper` at top (existing component).
- Stage 2–6 panels render based on `current_stage` derived from `submission_stages` (existing logic, no change).

### 2.5 Reopening

A Study row click in the dashboard navigates to `/studies/:id` regardless of status. Draft and Active studies use the same workspace component; the visible regions differ via status-gating logic above. No separate "resume" flow is needed — the URL is the resume.

## Section 3 — API surface

All endpoints under `/api`, Pydantic v2 schemas in [`src/api/schemas.py`](../../../src/api/schemas.py). Regenerate `frontend/src/api/types.gen.ts` via `npm run gen:api` after Pydantic changes.

### 3.1 New endpoints

```
POST   /api/studies
  body: {title: str, pi_name: str, description: str | None}
  201 → {id, title, pi_name, description, status, created_at, updated_at,
         initial_submission_id}

GET    /api/studies
  → [{id, title, pi_name, status, document_count, current_stage,
      created_at, updated_at}]
  newest first.

GET    /api/studies/:id
  404 if not found.
  → {id, title, pi_name, description, status, created_at, updated_at,
     submissions: [{
       id, kind, status, submitted_at, triage_classification,
       corpus_version, created_at,
       documents: [DocumentOut, ...],
       stages: [StageOut, ...]
     }, ...]}

PATCH  /api/studies/:id
  body: {title?, pi_name?, description?}
  409 if Study.status != 'draft'.
  200 → updated Study (without submissions list).

POST   /api/studies/:id/documents
  multipart form: file (binary), kind (str)
  409 if Study.status != 'draft'.
  400 on empty upload, invalid kind, missing filename.
  201 → DocumentOut (attached to the Initial Submission; background parse/deid queued).

POST   /api/studies/:id/submit
  no body.
  409 if Study.status != 'draft'.
  422 if Initial Submission has zero documents.
  200 → updated Study detail (now active).
  Side effects: study.status=active, initial.submitted_at=now,
  Stage 1 completed_at=now, Stage 2 entered_at=now,
  audit_events row 'study.submitted_for_review'.
```

### 3.2 Retained endpoints

```
GET /api/submissions/:id   — kept read-only for stage panels.
                              Returns existing SubmissionDetail shape.
```

### 3.3 Removed endpoints

```
POST /api/submissions      — removed. Upload flow goes through /api/studies + /api/studies/:id/documents.
GET  /api/submissions      — removed. List is per-study now.
```

Pre-pilot; no external consumers; no compatibility shim.

### 3.4 Audit events

New `audit_events.event_type` values:

| `event_type` | Payload | Emitted by |
|--------------|---------|------------|
| `study.created` | `{study_id, initial_submission_id}` | `POST /api/studies` |
| `study.details_updated` | `{study_id, fields_changed: [...]}` | `PATCH /api/studies/:id` |
| `study.document_attached` | `{study_id, submission_id, document_id, kind}` | `POST /api/studies/:id/documents` |
| `study.submitted_for_review` | `{study_id, submission_id}` | `POST /api/studies/:id/submit` |

These supplement, never replace, existing stage events (`stage.applicability_*`, etc.). All audit writes happen in the same transaction as the state change.

## Section 4 — Migration & data

### 4.1 Alembic migration `0006_studies.py`

Operations, in order:

1. Create `studies` table per §1.1.
2. `ALTER TABLE submissions ADD COLUMN study_id String(36) NULL` (FK constraint deferred).
3. `ADD COLUMN kind String(24) NOT NULL DEFAULT 'initial'`.
4. `ADD COLUMN parent_submission_id String(36) NULL` with FK to `submissions.id`.
5. `ADD COLUMN submitted_at DateTime NULL`.
6. **Backfill:**
   - For each row in `submissions`: insert a `studies` row with `title='(untitled)'`, `pi_name='(unknown)'`, `description=NULL`, `status='active'`, `created_at`/`updated_at`=`submissions.created_at`. Capture the new study id; update the `submissions` row with `study_id=<new id>`, `kind='initial'`, `submitted_at=submissions.created_at`.
   - For each row in `documents` with `kind='application'`: set `kind='complete_application'`.
   - For each row in `documents` with `kind='attachment'`: set `kind='other'`.
7. `ALTER TABLE submissions ALTER COLUMN study_id SET NOT NULL`; add FK constraint to `studies.id`; add CHECK on `kind` (SQLite emulates via table rebuild — Alembic batch-op mode).
8. Add index `ix_submissions_study_id`.

Downgrade is symmetric — drop FK, drop columns, drop table, reverse-rename document kinds (`complete_application`→`application`, `other`→`attachment`). Documents originally tagged with broader kinds may collapse — acceptable on rollback (pre-pilot).

### 4.2 Dev DB

Drop the committed `./irb_explorer.db` as part of this work. The next `make db-upgrade` builds it clean from migrations 0001 through 0006. The Makefile target stays unchanged.

### 4.3 Document requirements YAML

New committed file: [`corpus/document_requirements.yaml`](../../../corpus/document_requirements.yaml).

Shape (full matrix, transcribed from the v0.3 xlsx):

```yaml
# Source: SME spreadsheet ("document requirments.xlsx"), v0.3.
# Y = required for this review type
# M = conditional / "maybe" — required if applicable
# N = not applicable / not required
# Column key (preserves xlsx order): complete_application, protocol,
# consent, hipaa_auth, ib_drug_label, ifu_user_manual, fda_510k_pma_order,
# fda_ind_ide_letter, pharmacy_manual, lab_manual, survey,
# recruitment_material.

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

A loader stub `src/triage/document_requirements.py` exposes:

```python
def load_requirements() -> dict[str, dict[str, Literal["Y", "M", "N"]]]:
    """Return the matrix. Raises if file missing or shape invalid."""
```

The Stage 4 required-docs check (R5) imports this. This spec only ships the data file + loader + validation tests.

Per CLAUDE.md "Files Claude Code should not touch without confirmation," this file is **SME-owned content**. Engineering can edit shape/loader; citation/requirement value changes need SME sign-off, same governance as `corpus/check_to_section.yaml`.

## Section 5 — Hard constraints (CLAUDE.md §3.3 walkthrough)

| # | Constraint | This spec |
|---|------------|-----------|
| 1 | No hallucinated citations | Unchanged — `check_to_section.yaml` and `corpus.check_mapping validate` untouched. |
| 2 | No finding without paired evidence | Unchanged — findings model untouched. |
| 3 | No automated determination | Unchanged — HITL gates are per-Submission, not per-Study. |
| 4 | All LLM calls audit-logged | No new LLM call paths in this spec. Parse + de-id LLM paths unchanged. |
| 5 | Vocabulary discipline | Extended (§1.4). New enum values added to backend and propagated to frontend via openapi codegen. |
| 6 | Letters drafts until confirmed | Unchanged — no letter generation in this spec. |
| 7 | Stage applicability tracked | New audit event `study.submitted_for_review` records the Stage 1 → Stage 2 transition. No stage applicability changes. |

## Section 6 — Testing

### 6.1 New backend tests

- `tests/db/test_study_model.py` — create/read/update Study, cascade delete to Submissions and Documents, FK enforcement, status enum validation, `updated_at` auto-bumps.
- `tests/api/test_studies_api.py`:
  - `POST /api/studies` happy path + missing required fields + audit event written.
  - `GET /api/studies` listing + ordering + counts.
  - `GET /api/studies/:id` 200 + 404.
  - `PATCH /api/studies/:id` happy path + 409 on active Study.
  - `POST /api/studies/:id/documents` happy path + 400 (empty upload, bad kind) + 409 (active Study) + Document attached to Initial Submission.
  - `POST /api/studies/:id/submit` happy path + 409 (already active) + 422 (zero documents) + state transitions + audit event.
- `tests/api/test_submission_compat.py` — `GET /api/submissions/:id` still returns expected shape for stage panels.
- `tests/alembic/test_0006_backfill.py` — apply migration on a fixture DB seeded with v0.2-shape Submissions; assert each gets a `(untitled)` Study, `kind='initial'`, `submitted_at=created_at`; assert document kind renames applied.
- `tests/triage/test_document_requirements.py` — file loads; all 7 review types present as top-level keys; all 12 document kinds present per row; values ∈ {Y, M, N}; loader raises on file absent.

Existing 26 tests stay green.

### 6.2 No frontend tests in this spec

Repo has no frontend test runner yet; adding one is its own spec. Manual verification at end of implementation:

1. `make db-upgrade` from scratch builds the new schema.
2. `make dev` + `cd frontend && npm run dev`: create a Study, attach 3 documents with different kinds, see parse/de-id progress, click Submit, confirm Stage 2 panel renders.
3. Refresh the page on a draft Study and confirm state persists (the "reopen" requirement).
4. `npm run typecheck` clean after `npm run gen:api`.

## Section 7 — File map

Touched files:

```
src/db/models.py                          modify
src/api/schemas.py                        modify
src/api/studies.py                        new
src/api/submissions.py                    trim to GET-only
src/api/__init__.py                       register new router
src/app.py                                wire studies router
src/ingest/upload.py                      modify (attach_document targets Submission)
src/triage/__init__.py                    new (module init)
src/triage/document_requirements.py       new (loader stub)
alembic/versions/0006_studies.py          new
corpus/document_requirements.yaml         new
frontend/src/pages/DashboardPage.tsx      rewrite for studies list
frontend/src/pages/StudyPage.tsx          new (replaces SubmissionPage)
frontend/src/pages/SubmissionPage.tsx     delete
frontend/src/pages/NewStudyPage.tsx       new
frontend/src/components/IntakePanel.tsx   refactor into DocumentsPanel
frontend/src/components/DocumentsPanel.tsx new (replaces IntakePanel)
frontend/src/hooks/useStudies.ts          new
frontend/src/hooks/useSubmissions.ts      trim or delete
frontend/src/api/client.ts                regenerate types
frontend/src/App.tsx                      update routes
tests/db/test_study_model.py              new
tests/api/test_studies_api.py             new
tests/api/test_submission_compat.py       new
tests/alembic/test_0006_backfill.py       new
tests/triage/test_document_requirements.py new
docs/workflow_v0_3.mmd                    already committed
docs/workflow_v0_3.png                    already committed
irb_explorer.db                           delete (dev DB)
```

Total: ~22 new files, ~8 modified, ~3 deleted.

## Section 8 — Risks

- **Cascade delete on Study.** A `DELETE /api/studies/:id` would remove submissions, documents, llm_calls (via FK), audit_events (via FK), and submission_stages. This spec does not add a delete endpoint — but the model permits one. If we add it later, audit log retention may need a separate path. **Mitigation:** no delete endpoint in this spec.
- **`triage_classification` widened informally.** The column stays String(32) with no DB-level CHECK. Frontend / Pydantic enforce the seven values. R4 may want to add the CHECK then. **Mitigation:** Pydantic enum + tests cover writes from this code path.
- **Stage panels currently submission-keyed.** The migration of routes from `/submissions/:id` to `/studies/:id` requires every existing stage panel to be re-wired to take a `study_id` + resolve the active `submission_id` internally. Mechanical but touches every panel skeleton. **Mitigation:** the routes today are largely stub panels (Stage 2–6 ship in R3–R7); refactor is small now, would be painful later.
- **Migration backfill on real data.** Backfilled studies have synthetic `(untitled)` / `(unknown)` values. If real partner data lands before SMEs can rename them, dashboards will show ugly placeholders. **Mitigation:** dev DB is dropped now, so no synthetic rows persist; backfill only matters if/when v0.2 prod data ever exists, which (per pre-pilot status) it does not.
- **Document `kind` widens, but the analyst still chooses freely.** Nothing prevents an analyst from tagging a Pharmacy Manual as `other`. Stage 4 required-docs check (R5) treats absence by kind, not by content, so a mis-tag could miss a required doc. **Mitigation:** R5 will surface unrecognized-kind warnings; out of scope for this spec.

## Section 9 — Open questions for the SME / reviewer

Carried forward to the SME review packet (since removed), §5 items 8, 9, 11:

- **Q1.** Is the 7-type slate complete, or are there further splits the institution makes (e.g. Convened — Biospecimens, Convened — Behavioral)?
- **Q2.** For each `M` (conditional) cell in `corpus/document_requirements.yaml`, what is the trigger condition? E.g. consent form is `M` for exempt research — required when consent is being collected, otherwise N.
- **Q3.** Should drug/device classification at Stage 3 be inferable from any document kind alone (presence of `ib_drug_label` ⇒ Drug)? Or always LLM-mediated? — answered in R4.

These do not block this spec from being implemented; they shape later phases.

---

**Sign-off line for the reviewer:** approval here triggers `writing-plans` skill to break this into per-task implementation steps.
