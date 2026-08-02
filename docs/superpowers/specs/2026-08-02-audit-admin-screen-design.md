# Audit trail — admin browse + export screen (design spec)

**Date:** 2026-08-02 · **Status:** approved for planning · **Scope:** a 9th
admin tab that makes the existing `audit_events` table readable, filterable,
chartable, and downloadable — plus **hash chaining** so the record is
tamper-evident (§6). **Migration 0018** adds the chain columns and backfills
the existing rows.

> **Revision 2 (2026-08-02):** hash chaining was originally deferred to a
> follow-on. Pulled into scope on the reasoning that retrofitting a chain over
> a populated production table is materially worse than starting with one —
> the genesis point can never be earlier than the day you add it.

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
- `GET  /audit/verify` — walks the hash chain and reports integrity (§6.4).
  Takes no filter: the chain is only meaningful whole.

The first four take the filter as query params bound to `AuditFilter`.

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

Every export also carries the chain manifest described in §6.5 — head hash,
seq, verification result — which is what makes each download a witness rather
than just a dump.

### Every export logs itself

Each export writes `audit.exported` with `{format, redaction, filter,
row_count, head_hash}`. The audit trail documents its own egress — which is the
property an auditor actually wants when asked "who took a copy of this, and
when?" Recording the head hash alongside means the log itself says which
version of history each copy witnessed.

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

## 6. Hash chaining — `src/audit/chain.py` + migration 0018

Each row hashes its predecessor, so modifying or deleting any row breaks every
hash after it.

### 6.1 Schema (migration 0018)

Two columns on `audit_events`:

- `prev_hash` — `String(64)`, the predecessor's `row_hash`. The genesis row
  uses 64 zeros.
- `row_hash` — `String(64)`, indexed. SHA-256 over the canonical serialization.

Plus a singleton table `audit_chain_head` (`id=1`, `head_hash`, `seq`,
`updated_at`). It exists to serialize writers (§6.3), not merely to cache the
tail.

**Backfill:** the migration walks existing rows in `(timestamp, id)` order and
chains them. Be honest about what that means — chaining proves nothing about
what happened *before* the chain existed. The genesis hash certifies the state
of the table on migration day and nothing earlier. This is exactly why it is
being added now rather than after a pilot accumulates a year of rows.

### 6.2 What gets hashed

```
row_hash = sha256(
    prev_hash + "\n" +
    id + "\n" +
    timestamp.isoformat(timespec="microseconds") + "\n" +
    (user_id or "") + "\n" +
    (user_id_fk or "") + "\n" +
    (submission_id or "") + "\n" +
    event_type + "\n" +
    json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
)
```

Canonical serialization is the whole game: sorted keys and fixed separators,
because Python dict ordering is not a stability guarantee across processes, and
a fixed timestamp precision because SQLite and Postgres round differently. A
chain that fails to verify for formatting reasons is worse than no chain — it
trains the operator to ignore the banner.

### 6.3 Serialization — the hard part

A chain needs a total order, and `record_event` is genuinely called
concurrently: `db/session.py` sets `check_same_thread=False`, and stage runners
write from FastAPI `BackgroundTasks`. Two concurrent callers that both read the
same tail would fork the chain.

Every write therefore locks the `audit_chain_head` row, reads the tail, inserts,
and updates the head — all in one transaction. Contending on a single row is
what forces the total order.

**This surfaces a latent problem.** `_build_engine()` sets no `busy_timeout`
and no WAL mode, so concurrent writes can already raise "database is locked"
today; the chain makes that contention explicit and frequent rather than rare.
Migration 0018 work therefore includes setting `journal_mode=WAL` and
`busy_timeout` on SQLite connections. Postgres uses `SELECT … FOR UPDATE` on
the head row.

**Known cost, accepted:** when a caller passes its own `session`, the head lock
is held until *that* caller commits, serializing all audit writes for the
duration. Acceptable at IRB traffic levels, and callers should record events
late in their transaction rather than early. Flagged so it is a known
trade-off rather than a surprise under load.

Rollback semantics are unchanged: with a caller-supplied session, the head
update and the event insert are in the caller's transaction and revert together.

### 6.4 Verification

`verify_chain(session, *, since=None) -> ChainReport` walks in `seq` order and
recomputes. Returns `{ok, rows_checked, first_divergent_id, first_divergent_at,
head_hash}`. Linear and cheap — seconds for 50k rows.

Exposed as `GET /api/admin/audit/verify`, run on Audit-tab load.

**On failure: surface prominently, never block.** A red banner names the first
divergent row and its timestamp. The system keeps working and export keeps
working. A broken chain is evidence to investigate, not a reason to halt an IRB
office — and refusing to export would deny an investigator the very record they
need to investigate the break.

### 6.5 Anchoring — every export is a witness

Chaining alone is defeatable: anyone with database write access can rewrite
rows *and* recompute the chain, and it verifies clean. The chain raises the bar;
it does not make tampering impossible. Saying otherwise would misrepresent what
this buys.

So every export embeds a manifest — `head_hash`, `seq`, row count, filter,
export timestamp, and the verification result at export time. An auditor who
retained last quarter's export holds a **witness**: if the record is later
rewritten, the old head will not match the new one. Each export becomes an
anchor point, at no infrastructure cost.

In CSV the manifest is a comment header; in JSONL a first metadata line; in the
PDF a cover block.

## 7. Frontend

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

The chain-verification banner (§6.4) renders above all three regions when
`ok` is false, naming the first divergent row and timestamp.

## 8. Testing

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
- **Authorization** — non-admin gets 403 on all five endpoints; unauthenticated
  gets 401.

### Chain tests (§6)

- **Detection** — mutate a payload mid-table, verify reports `ok=False` and
  identifies *that* row as first-divergent. Same for a deleted row.
- **Canonical stability** — a payload built with keys inserted in a different
  order hashes identically. Guards the failure mode where the chain breaks for
  formatting reasons and trains operators to ignore the banner.
- **Timestamp precision** — round-tripping a row through the DB does not change
  its hash.
- **Concurrency** — N threads calling `record_event` simultaneously produce a
  chain that verifies, with N rows and no fork. This is the test that earns
  §6.3; run it against SQLite with WAL enabled.
- **Rollback** — an event recorded in a caller transaction that then rolls back
  leaves the head unchanged and the chain intact.
- **Backfill** — migration 0018 against a table with pre-existing rows produces
  a chain that verifies from genesis.
- **Manifest** — every export format carries the head hash; two exports of the
  same filter with no writes between them carry the same head.
- **Never blocks** — with a deliberately broken chain, `/audit/events` and
  every export format still return successfully.

## 9. Explicitly out of scope

- **Periodic external anchoring.** Writing the head hash on a schedule to
  somewhere the app cannot rewrite (an append-only file, syslog, an emailed
  digest) is stronger than export-embedded witnesses, but needs operator setup
  and a decision about where. The export manifest (§6.5) covers the realistic
  audit case; revisit if a pilot site's security review asks for more.
- **Retention interaction.** The sweeper tombstones `documents` and
  `llm_calls` blobs but never `audit_events` — the trail outlives what it
  describes, by design. Rows referencing purged blobs stay readable; the screen
  does not need to resolve them.
- **Editing or deleting events.** The table is append-only. No endpoint in this
  spec writes to it except the `audit.exported` event.
- **Cross-instance aggregation.** That is the signal subsystem's job
  (design.md §21) and stays content-free.
