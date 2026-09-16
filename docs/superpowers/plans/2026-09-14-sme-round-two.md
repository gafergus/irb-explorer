# SME round two — 2026-09-14

Eight items from the SME, decided by the product owner the same day. Item 7
(UX quotes) is theirs; item 8 (consistency) is verified done — 7 of 7
identical on the 2026-09-13 measurement, and the filename leak that re-asked
the model on a rename is fixed in `60b1092`.

Six remain. Three decisions are made here rather than asked, so they can be
overruled before code lands rather than after.

## Decisions made

**D1. The learning loop turns on, admin-curated.** SME ask 4.2 (2026-08-15)
declined it and `learning/policy.py` hard-gates it off. The SME now asks for
admins to integrate *some* analyst corrections and see how each will change
behaviour. That is the loop, with a human in the gate. The hard gate becomes
an admin-approval gate; `KNOWN_CONFLICTS`-style, the reversal is recorded
where the gate is, with the date and who asked.

**D2. Five stages, not six.** Stage 6 (post-approval) is an enum value and a
stage row — no package, no routes, nothing built. It goes. PI responses are
reviewed inside Stage 5, which already has the contingent revision loop; what
is added is the model re-running the affected checks on the resubmission.
design.md's "6-Stage Architecture" section is updated with the reason.

**D3. Assignment is per submission, admin-assigned, analyst self-claimable.**
A submission is the unit of review, so it is the unit of assignment. A module
admin assigns; an analyst may claim an unassigned one. Reassignment is
audited. `assigned_to` is snapshot-attributed like every other actor column
(`assigned_to` + `assigned_to_name`, no FK) — see "Attribution is a snapshot".

## Migration numbers, assigned up front

Parallel work must not collide on the chain. `0036` is head.

| # | Item | Table / change |
|---|---|---|
| 0037 | #4 queue | `submissions.assigned_to`, `assigned_to_name`, `assigned_at` |
| 0038 | #3 Stage 5 | `revisions` gains `pi_response_document_id`; `submission_stages` rows for `post_approval` marked `not_applicable`; enum value retired |
| 0039 | #2 KB conflicts | `kb_policy_conflicts` (chunk id, section id, model rationale, admin disposition) |
| 0040 | #1 learning | `learning_proposals` disposition columns (`approved_by`, `approved_by_name`, `approved_at`, `effect_summary`) |

Each migration's docstring names the SME item and the date.

## Work packages

Each is a worktree branch off `main`, merged in the order below. Frontend
shared files (`AppShell.tsx`, routes) are touched by #4 only; the others add
components and pages without editing shared navigation.

### WP-5 — Copy buttons (small)

`navigator.clipboard.writeText` on: each finding (text + evidence + citation),
each stipulation, the determination letter body, the clarification letter body,
the determination outcome line. One shared `<CopyButton>` primitive; toast on
success. No backend. `127.0.0.1` is a secure context so the clipboard API is
available in WKWebView.

### WP-6 — Branding fails loudly (small–medium)

`branding/pipeline.py` has two stacked `except` blocks that fall through to
scraped candidates and then to `#000000`. The user sees a black kit and no
message. Fix:

- Record the failure reason on `brand_kit_versions` (new nullable column
  `extraction_error`; migration folded into 0039 to keep the chain short, or
  its own 0041 if #2 lands first — whichever agent reaches it assigns).
- Surface it in the wizard: "Extraction failed: <reason>. The kit below was
  built from fallbacks — confirm only if it looks right." Never silently
  present a fallback as a result.
- Check the likely cause on the SME's machine: Playwright's Chromium is an
  install-time download. If `render_page` fails because the browser is
  absent, say *that*, with the install instruction.

### WP-2 — KB conflicts with the regulation (medium)

At ingest (`kb/ingest.py`, after chunking), for each chunk run one gateway
call: system prompt fences it as institutional policy; user prompt carries the
chunk and the pinned sections it most resembles (reuse retrieval against the
corpus: embed the chunk, top-k against § 46.1xx headings); ask "does this
passage conflict with any cited provision — permit what it forbids, forbid
what it requires, or misstate a threshold?" Structured output: `conflicts:
[{section_id, kind, quote_from_policy, quote_from_regulation, rationale}]`.

- Store in `kb_policy_conflicts`. Admin KB tab gains a "Conflicts" panel per
  document: list, each with accept-as-flagged / dismiss-with-reason, audited.
- A flagged chunk is still retrieved — the SME wants the inconsistency *called
  out*, not the policy hidden — but its KB block carries a one-line notice:
  "This institutional passage was flagged as conflicting with § 46.xxx on
  <date>; the regulation governs."
- Cost is one call per chunk, once. Bounded by `MAX_ML_PACK_BYTES`-style
  ceiling on chunks per ingest; log the spend.
- Prompt is `llm/prompts/kb_conflict_check.py`, versioned. Citations resolve
  through `corpus.loader` or the finding is dropped — same rule as findings.

### WP-3 — Stage 5 absorbs PI responses; Stage 6 goes (medium)

- Migration 0038 as above. `StageName.POST_APPROVAL` removed; every reference
  (`jurisdictional/decisions.py` short-circuit tuples, `determination/
  workflow.py:204`, `db/models.py:219`) updated. Existing `post_approval`
  stage rows set `not_applicable` with an audit note rather than deleted.
- After a letter is confirmed, the study panel offers two actions: **Close
  study** (existing `POST /api/studies/{id}/close`) or **Record PI response**.
- Recording a PI response: upload the response document(s) as a new
  revision (existing `record_revision`), tagged `pi_response`. Then a new
  endpoint `POST /api/submissions/{id}/revisions/{rev}/review` re-runs the
  review checks that produced the open stipulations, against the revised
  submission text (original documents + response), with `bypass_cache=True`
  since this is a deliberate re-ask. Findings land as a new set linked to the
  revision; adequacy is proposed per stipulation from whether its originating
  check now passes; the analyst confirms adequacy as today.
- `finalize_after_revision` unchanged. The loop can repeat.

### WP-4 — Assignment and the queue (large; the one they need most)

Backend:
- Migration 0037. `assign_submission(session, submission_id, to_user_id,
  actor)` in `src/review/assignment.py` — the only writer, same discipline as
  `grant_module_role`. Refuses assignment to someone with no role in
  IRB Review. Writes `review.assigned` / `review.reassigned` /
  `review.unassigned` (add to `audit/scope.py`, module scope).
- `PUT /api/submissions/{id}/assignee` (module admin, or the analyst
  claiming an unassigned one), `DELETE` to unassign.
- `GET /api/admin/queue` — module admin. Per open submission: study title,
  protocol number (the study's external id — confirm which column; if none,
  add `studies.protocol_number` in 0037), assignee, current stage, time in
  current stage, time since intake, whether a run is live
  (`run_progress`). Sorted oldest-first by default.
- `AuditFilter` already filters by user; the queue links each row to the
  audit trail pre-filtered to that submission.

Frontend:
- Admin landing page becomes the **Queue** — the table above, sortable,
  with assign/reassign inline. The audit trail moves to its own tab and to a
  panel inside the study record (link from the queue row).
- Analyst home shows *my* queue.
- `AppShell.tsx` nav updated; this is the only WP that edits it.

### WP-1 — Admin-curated learning (medium)

- `learning/policy.py`: the hard gate becomes "approved proposals only".
  Reversal recorded in the module docstring with the SME's 2026-09-14 words.
- Migration 0040.
- Admin **Learning** tab: pending analyst corrections (from dispositions
  with `modify` and from steers), each showing: the original finding, what
  the analyst changed, and **what integrating it does** — rendered as the
  calibration example it would become and which check prompt it would be
  injected into. Approve / reject with reason, audited
  (`learning.proposal_approved` / `_rejected`, module scope).
- Approved proposals flow into `example_sets` as today; nothing else
  changes downstream, so the determinism cache invalidates by construction
  (the example set is in the prompt hash).

## Order

WP-5 and WP-6 first (small, independent, unblock the SME's daily use). Then
WP-2. Then WP-4, which is the biggest and needs the UX quotes to land well —
build the data and the API now, and a plain first table so it is usable before
the UX work. WP-3 and WP-1 after, since both change workflow and are better
demonstrated on a build the SME already trusts.

## Not in this round

- The per-user delete endpoint (still open from 0031).
- The provider-integration test suite (named in a1f8a08; separate).
