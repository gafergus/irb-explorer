# Signal and Moat — why the telemetry substrate exists

**Audience: internal founder strategy. Not SME-facing.** This document is
the "why" behind the cross-institutional signal subsystem. The engineering
spec is [design.md §21](../../design.md); the code is
[`src/telemetry/`](../../src/telemetry/); the taxonomy is
[`corpus/suggestion_catalog.yaml`](../../corpus/suggestion_catalog.yaml).

## 1. The three-layer ownership split

Everything the product learns lives in exactly one of three layers, and
each layer has a different owner and a different economics:

**(a) Institution-specific calibration — stays home.** Gate-prompt
guardrails tuned to this IRB's borderline cases, the SOP-shaped severity
judgments, the local document-requirements matrix overrides, the
per-customer false-positive list. This layer is the product's value to
*that* customer, and its value to us is **lock-in, not a global model**.
It never aggregates well — one institution's "program evaluation is not
research" line is another's committee debate — and trying to pool it
destroys both its local precision and the customer's trust.

**(b) The regulatory/logic layer — ours, portable.** The pinned corpus,
the check→section mapping, the 6-stage applicability model, the prompt
library, the letter slot machinery. Built once, improved centrally,
pushed out to every deployment on corpus sync. This is the product.

**(c) Cross-institutional signal — the only compounding layer.** Which
suggestions get surfaced, and what analysts do with them, across every
deployment. This is the only asset where customer N+1 makes the product
better for customers 1..N — the only genuine cross-account flywheel.

The hinge: layer (c) is **extractable only if instrumented from day
one**. It is not retrofittable. Every suggestion needs a stable ID and
every analyst action needs a content-free event from the *first*
deployment, or the early data — the data from exactly the design-partner
institutions whose dispositions are most instructive — is gone. That is
why the substrate shipped ahead of R3/R5/R6, riding the audit log we
already had to build for the customer's own compliance need. Local
`signal.*` rows keep `submission_id`/`user_id` because the *customer*
needs a complete audit trail; the export aggregates them away because
*we* only need the histograms. **One mechanism, two purposes. Build it
once, instrument it for both from the start.**

## 2. What crosses the boundary

In descending value, and descending willingness-to-share:

1. **Content-free telemetry keyed to rule IDs.** Per `suggestion_id`:
   surfaced counts, outcome-code histograms, disposition-action
   histograms. Imagine: "At 9 of 12 sites, `review.check.data_monitoring`
   suggestions are rejected >40% of the time on minimal-risk chart
   reviews" is a prompt-engineering goldmine and contains zero protocol
   content.
2. **Structured override events with reason codes.** The
   `signal.suggestion_dispositioned` event: action + reason code
   (`false_positive`, `evidence_insufficient`, `local_policy`,
   `duplicate`, `analyst_judgment`). `local_policy` rejections map where
   institutions diverge from the regulation — that's taxonomy fuel.
   `false_positive` rejections are a free, continuously-updated eval set.
3. **Rare, opt-in, sanitized exemplars.** Future, individually
   negotiated, never default. A handful of de-identified hard cases per
   year would sharpen prompts more than a million counts — but only
   under explicit per-exemplar agreement.

**What never crosses:** raw protocols, applications, determinations,
precedent text, letters, analyst notes, PHI. Not "we promise not to send
it" — there is no schema slot it could occupy (see §5).

## 3. Two cadences, never collapsed

- **Signal flows in continuously** — accumulating locally on the audit
  log as analysts work, leaving the instance only when an operator pulls
  the export bundle.
- **Corpus/logic updates flow out periodically** — `make refresh-corpus`,
  operator-driven, pinned, diffed.

These are separate mechanisms on separate schedules with separate
consent surfaces. The moment they share a pipe, "your data never leaves"
becomes an audit finding instead of a fact. Design.md §21.6 makes this a
rule: no path may piggyback signal upload on corpus refresh or vice
versa.

## 4. The moat stack

Be precise about what is and isn't a moat:

- **Embeddedness is retention, not a moat.** Being the analyst's daily
  workspace and the audit record-of-record makes a customer hard to
  lose. It does not make customer 13 easier to win.
- **Peer benchmark** — compounding. "Your override rate on
  `juris.gate.is_research` is 3× the cohort median" is a product feature
  no single-tenant competitor can fake. Requires density; see sequencing.
- **Reference/trust flywheel** — compounding. IRB directors talk to each
  other constantly and buy on peer reference. Each successful deployment
  plus reference rights lowers the next sale's cost.
- **Taxonomy ownership** — compounding and quiet. **The suggestion
  catalog IS the taxonomy asset.** If `review.check.informed_consent`
  and the reason-code vocabulary become how partner institutions talk
  about pre-review, every benchmark, every integration, every dataset is
  keyed to *our* schema. The catalog *IDs* are SME-validated (A1,
  2026-06-08 — no split, merge, or rename), which means the IDs are
  stable enough to build on; the *reason codes* still pend B3.

**Sequencing:** depth + audit-record-of-record at the first sites →
public references → peer benchmark only once density makes the cohorts
non-trivial (a 3-site "benchmark" is an anecdote and a deanonymization
risk). Everything keyed to our taxonomy throughout, from event one.

## 5. The contract hinge

The data-rights + reference-rights clause goes in **deal one**, framed
exactly as: *content-free, your data never leaves, here is exactly what
we collect.* The content-free invariant is what makes that framing
**literally true and demonstrable** rather than a privacy-policy
platitude. In a procurement review we can point at:

- `src/telemetry/models.py` — frozen, `extra="forbid"` event models;
  pattern-constrained identifier fields; a structural deny-unknown type
  walker (`annotation_contains_forbidden_str`) that fails CI on any
  un-allowlisted `str` field and unconditionally bans prose-shaped field
  names (`note`, `rationale`, `excerpt`, …).
- The settings API — `PUT /api/admin/settings/telemetry` accepts only
  `{export_enabled}` and 422s anything else, so consent cannot be
  flipped through a side door.
- The consent-gated export — `GET /api/admin/signal/export` returns 409
  without both an export toggle *and* a recorded consent event
  (`signal.consent_recorded`, written before the consent state persists).
- The bundle schema itself — counts, histograms, an opaque instance
  UUID, corpus/catalog versions, month-coarse dates. Nothing else fits.

"Inspect the schema; there is no field your protocol could leak
through" is a sentence a privacy office can verify in an afternoon.
The consent-clause *wording* is an SME/counsel ask (G7 in the current
asks packet); the mechanism is already built and demonstrable.

## 6. Honest cautions

- **The network effect is thin.** IRB suggestion volume is modest — a
  mid-size institution runs hundreds of submissions a year, not
  millions of events — and SOP variance across institutions injects
  noise into every cross-site histogram. The signal sharpens prompts and
  powers benchmarks; it does not train a foundation model. Size the
  story accordingly.
- **Advisory-not-determinative must hold.** The signal records *how*
  determinations were reached; it must never *make* them. The multiple
  HITL gates are already hard constraints (design.md §3.3) and the
  signal subsystem adds a ninth: no protocol content in the stream. Any
  feature that nudges an analyst toward "the cohort approves these"
  before their own review crosses the line the whole product stands on.
- **The durable moat remains embeddedness plus the per-customer tuned
  instance** — layer (a) lock-in plus record-of-record gravity. The
  cross-institutional signal is the *precision and credibility
  mechanism* layered on top: it makes the product measurably better and
  the references measurably stronger. Treat it as compounding advantage,
  not as the business.

## 7. Pointers

- design.md §21 — the engineering spec (events, invariant enforcement,
  consent gate, future emitter call sites).
- `src/telemetry/` — models, emit chokepoint, instance identity, export.
- `corpus/suggestion_catalog.yaml` — the taxonomy asset, SME-reviewable.
- Reason codes ratified 2026-08-15 (SME ask 2.4). The consent clause is an
  engineering draft in `src/telemetry/consent_clause.py` pending counsel.
