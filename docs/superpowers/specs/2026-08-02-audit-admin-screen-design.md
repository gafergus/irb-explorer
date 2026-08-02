# Audit trail — admin browse + export screen (design spec)

**Date:** 2026-08-02 · **Status:** approved for planning · **Scope:** a 9th
admin tab that makes the existing `audit_events` table readable, filterable,
chartable, and downloadable. **No migration** — this adds read surface over a
table that has been written since day one.

The audit trail is currently write-only: `src/audit/log.py` appends, and
nothing in the product reads it back. 56 event types across 15 namespaces
(`auth · brand · deid · determination · juris · llm · mlpack · parse ·
retention · review · settings · signal · stage · study · triage`) accumulate
with no way to see them short of opening the SQLite file.

## 0. The constraint that shapes everything

**Audit payloads are not content-free.** They carry user emails
(`auth.user_created`), usernames (`auth.local_admin_created`), OIDC
`subject_id`s, and document filenames (`study.document_attached`) — and a
filename like `SmithJ_consent_v2.pdf` is itself identifying.

That is correct for a compliance record and must not change. But it means a
download is a genuine data-egress surface, unlike the signal export
(design.md §21), which is structurally content-free and consent-gated. The
two are different in kind:

| | Signal export | Audit export |
|---|---|---|
| Content | Catalog IDs, enum codes, counts | Everything as stored |
| Enforcement | Schema (`extra="forbid"`, no free-text) | None — fidelity is the point |
| Gate | Recorded consent + toggle, else 409 | Admin role |
| Leaves the instance | By design, to a peer network | Only to the operator's own disk |

The audit export is therefore admin-only, self-logging, and offers a redacted
variant for the cases where the record travels beyond the IRB office.

## 1. Screen shape

One new tab, **Admin → Audit** (joining the existing eight: Authentication,
Storage, LLM Provider, Environment, Retention, Users, Signal, Components),
with three regions over a single shared filter bar. The filter is the spine:
it drives all three regions *and* the export scope. This is what lets one
screen serve three jobs without blurring into a general-purpose table nobody
can use.

```
┌─ FILTER ────────────────────────────────────────────────┐
│ date range · event types (grouped) · submission · user  │
│ · payload search                        [1,284 events]  │
└─────────────────────────────────────────────────────────┘
┌─ A: PULSE ──────────┐ ┌─ C: EXPORT ────────────────────┐
│ stat tiles          │ │ CSV · JSONL · PDF              │
│ volume over time    │ │ ◉ Full  ○ Redacted             │
│ top event types     │ │ "1,284 events, current filter" │
└─────────────────────┘ └────────────────────────────────┘
┌─ B: TIMELINE ───────────────────────────────────────────┐
│ reverse-chron · grouped by submission when filtered     │
│ · expandable payload JSON                               │
└─────────────────────────────────────────────────────────┘
```

- **A — Pulse** (operational health): stat tiles (total, failures, LLM calls,
  distinct submissions), volume-over-time bars, top event types.
- **B — Timeline** (incident investigation): reverse-chronological list,
  grouped by submission when the filter narrows to one, payload JSON
  expandable per row.
- **C — Export** (compliance evidence): format × redaction, always scoped to
  the current filter, with a live count of exactly what will be written.

The filter state is URL-synced, so a filtered view is bookmarkable and can be
pasted to a colleague.

## 2. `src/audit/query.py` — the load-bearing piece

One module turns a `AuditFilter` (Pydantic) into a SQLAlchemy query.

```python
class AuditFilter(BaseModel):
    start: datetime | None = None
    end: datetime | None = None
    event_types: list[str] = []      # exact ids, or "juris.*" namespace globs
    submission_id: str | None = None
    user: str | None = None          # matches user_id or user_id_fk
    payload_contains: str | None = None
```

`build_query(session, filt)` returns the query; `count(session, filt)` returns
the total.

**Why this matters:** the list endpoint and the export both call it. "What you
see is exactly what you download" is then true *by construction*, not because
two code paths happen to agree. A test asserts the invariant directly (§7).

Filtering is server-side throughout. `event_types` accepts namespace globs so
"show me everything jurisdictional" is one chip rather than four.

## 3. API — `src/api/admin/audit.py`

Admin-only (`require_admin`), mounted under `/api/admin`.

- `GET  /audit/events` — cursor-paginated on `(timestamp DESC, id)`. Cursor,
  not offset: the table is append-only and offset pagination would skip rows
  as new events land mid-scroll.
- `GET  /audit/summary` — Region A aggregates. SQL `GROUP BY` (by day, by
  event type, failure count); never fetch-all-then-count-in-Python.
- `GET  /audit/facets` — distinct event types + users present, for the filter
  dropdowns. Cheap `DISTINCT` queries.
- `GET  /audit/export?format=csv|jsonl|pdf&redaction=full|redacted` — takes
  the same filter params, streams the result.

All four take the filter as query params bound to `AuditFilter`.

## 4. Export — `src/audit/export.py`

Three serializers over the shared query.

- **CSV** — flat columns (`timestamp, event_type, submission_id, user_id`) plus
  `payload` as a JSON string in the last column. What a QA officer opens in
  Excel.
- **JSONL** — one event per line, payload nested and intact. Lossless; greps
  well; round-trips.
- **PDF** — formatted chronology via `reportlab` (**already a dependency** —
  `pyproject.toml` carries it for the native-parser test fixtures, so no new
  package).

CSV and JSONL stream via `StreamingResponse` over a server-side cursor
(`yield_per`), so a 50k-row export never materializes in memory.

**PDF is capped at 5,000 events** and says so plainly when the filter exceeds
it, rather than appearing to work and then hanging. A 50k-event PDF serves
nobody; the cap is a real limit, honestly surfaced, not a silent truncation.

### Every export logs itself

Each export writes `audit.exported` with `{format, redaction, filter, row_count}`.
The audit trail documents its own egress — which is the property an auditor
actually wants when asked "who took a copy of this, and when?"

## 5. Redaction — `src/audit/redact.py`

Two modes.

- **Full** — events exactly as stored. The compliance record. A redacted audit
  trail is not evidence.
- **Redacted** — for when the record travels beyond the IRB office (a vendor,
  an external reviewer):
  - emails / usernames / `subject_id` → stable per-instance HMAC, so a reader
    can still **correlate** one actor across rows without learning who they
    are. Correlation is usually the analytical point; identity rarely is.
  - document filenames → dropped entirely (they are free text and can carry a
    subject name).
  - all other payload keys → passed through.

The HMAC salt is generated once and stored in the encrypted settings store
(`src/settings/store.py`), so hashes are stable across exports from the same
instance and meaningless across instances.

**Scope note (resolved during design):** "scoped export" is not a third
redaction mode — it is orthogonal, and the filter already provides it. The UI
therefore has a Full/Redacted toggle plus scope-follows-filter, with a
prominent line stating what is about to leave the instance. Approved
2026-08-02.

## 6. Frontend

`AdminPage.tsx` gains a 6th tab. New `frontend/src/components/audit/`:
`AuditFilterBar`, `AuditPulse`, `AuditTimeline`, `AuditExport`. Hooks in
`useAdmin.ts` alongside the existing admin queries.

**Charts: hand-rolled SVG, no new dependency.** The three visuals needed
(volume bars over time, top-types horizontal bars, stat tiles) are simple, and
this is a PyInstaller-bundled desktop app where every dependency is bundle
weight. Recharts (~500 KB) remains the fallback if interaction requirements
grow. Follow the `dataviz` skill for palette and form; theme via the existing
brand CSS variables so charts inherit the institution's kit.

Native `<select>` elements need both `aria-label` and `title` (CLAUDE.md
frontend conventions).

## 7. Testing

- **Query builder** — each filter dimension in isolation; combinations;
  namespace globs; empty filter returns everything.
- **The invariant** — for a given filter, the ids returned by `/audit/events`
  (paged to exhaustion) equal the ids in the export. This is the test that
  makes §2 worth doing.
- **Redaction** — structural, over **all 56 event types**: no value matching
  an email pattern, no key in the filename/subject_id set, survives redacted
  mode. Written so a *new* event type with a new PII key fails the test rather
  than slipping through.
- **HMAC stability** — same user → same hash within an export and across two
  exports; different instance salt → different hash.
- **Streaming** — a large result set does not materialize (assert the response
  is a streaming type and the query used `yield_per`).
- **PDF cap** — over-cap filter returns the documented message, not a partial
  file presented as complete.
- **Self-logging** — every export writes exactly one `audit.exported`.
- **Authorization** — non-admin gets 403 on all four endpoints; unauthenticated
  gets 401.

## 8. Explicitly out of scope

- **Hash chaining / tamper-evidence.** A compliance-grade trail often wants
  each row to hash its predecessor so alteration is detectable. We do not have
  that. It is a schema change, a migration, and a backfill — a bigger idea than
  a viewing screen, and it should be decided on its own merits rather than
  smuggled in here. Flagged as a follow-on.
- **Retention interaction.** The sweeper tombstones `documents` and
  `llm_calls` blobs but never `audit_events` — the trail outlives what it
  describes, by design. Rows referencing purged blobs stay readable; the screen
  does not need to resolve them.
- **Editing or deleting events.** The table is append-only. No endpoint in this
  spec writes to it except the `audit.exported` event.
- **Cross-instance aggregation.** That is the signal subsystem's job
  (design.md §21) and stays content-free.
