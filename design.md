# IRB Pre-Review System: Design Document

Distribution name: `irb_explorer` (declared in `pyproject.toml`).
Modules under `src/` import as their directory names.

## 0. Revision History

**v0.8.5 — The last three caveats closed (2026-09-05, branch
`feat/identity-and-module-roles`).** No new migration and no schema change.
Amends the three v0.8.4 paragraphs below that recorded these as open.

**Migration 0031's Postgres arm has now executed against real rows.**
`tests/auth/test_upgrade_from_a_populated_install.py` hardcoded
`sqlite3.connect` and a `sqlite:///` URL, so `make test-pg` ran the one
migration test that matters on SQLite — a Postgres job reporting a pass it had
not performed. It now builds its populated install wherever the suite points:
a temp file on SQLite, a schema of its own inside `TEST_DATABASE_URL` on
Postgres (`_pg_fk_name` resolves against `current_schema()`, which is what
lets that separation work without touching a migration). A new assertion,
`test_a_person_can_be_deleted_and_their_work_still_names_them`, is what turns a
skipped constraint drop into a failure — every other assertion in the file
passes whether or not 0031 dropped anything, which is precisely that arm's
silent failure mode. See `docs/postgres.md`.

**The vendor-tier tripwire now watches every file that serves a route.** Its
scan read `src/api/**` plus `web/brand_routes.py`, leaving
`modules/consent/api.py`, `web/routes.py`, `mockidp/server.py` and `app.py`
outside it — and a module's own `api.py` is the likeliest place a vendor-gated
surface would ever land. The scan is now AST-driven over all of `src/`,
catching both `APIRouter(...)` and `include_router(...)`, and pins its own
coverage.

**The request body is capped at the transport, not just at the route.**
`MAX_PACK_BYTES` prevented the second copy and the install; it could not
prevent the first, because `UploadFile` spools the whole body to disk before a
route body runs. `api/body_limit.py::BodySizeLimitMiddleware` counts the body
as it arrives and refuses over `MAX_REQUEST_BODY_BYTES`, so the application
below never asks for the next chunk. That cap is deliberately LOOSER than
`MAX_PACK_BYTES` — an envelope's worth — so an oversized pack still gets the
readable 422 that names the limit rather than a bare 413 from a layer that has
never heard of a module pack.

**v0.8.4 — Review fixes: the upgrade escalation, and four numbers that were
wrong (2026-09-05, branch `feat/identity-and-module-roles`).** No new
migration and no schema change. §15.8, §16.2a, §16.4, §22.9 and §23.6 amended.

**Migration 0029's backfill now reads `users.role`, not `user_module_roles`.**
Composed with 0028 — which maps every `role != 'user'`, the retired `reviewer`
included, to `irb_review:admin` — the derived rule made every former content
reviewer a system administrator on any single-module install, which is every
install today. Neither migration contains that defect alone, so the test that
catches it (`tests/auth/test_upgrade_from_a_populated_install.py`) seeds a
pre-branch install and runs 0028 → 0032 over it.

**The vendor tier is declared and gates no route, and now says so.** Three
docstrings described a live `super_admin_grants` row as conferring access;
`LastSystemAdminError` went further and offered it as a recovery path from a
lost system administrator, which it cannot be. `tests/auth/
test_router_scoping.py::test_the_vendor_tier_gates_no_route_yet` pins the
emptiness, so mounting it is a deliberate act. *Its scan reached only
`src/api/**` at the time; widened to every route-serving file in v0.8.5.*

**Two migrations stopped being able to destroy what they created.** 0031's
downgrade dropped all seventeen `*_name` snapshot columns — the only surviving
record of an actor who has since been deleted — and now refuses. Its Postgres
arm had a schema-unqualified FK lookup and a `None` result that skipped the
drop while reporting success; both were fixed statically here and marked
UNPROVEN. *That arm has since executed against a populated Postgres install —
see v0.8.5 above; the UNPROVEN note is discharged.*

**`POST /modules/{id}/install-file` is capped** at `MAX_PACK_BYTES` like the
URL path. It is the door where an unpinned archive is allowed, so it is the
less-verified of the two, not the more. *That cap governed what the route
wrote, not what arrived; the spool is capped at the transport as of v0.8.5.*

**Four figures in this document were wrong** and are corrected with their
counting methods: §16.4's gate table said "four factories" and listed the
`require_install_admin` that the 2026-09-04 split removed (five, and the
conflated name is the bug those three escalations came through); "two of the
four gate no route" (one — Consent's router declares `require_module_member`);
§22.9's "21 prefixes / two built dynamically" (112 event types across 22
prefixes; 6 call sites producing 8 event types); §23.6's "three rails" (six).
§16.2a's 36/15 survives counting and now carries the command that produces it.

**v0.8.3 — The module system: a product is code plus an entitlement
(2026-09-05, branch `feat/identity-and-module-roles`).** §23 is new; §5.13,
§8 and §16.4 are unaffected in substance but now read against a spine that
belongs to one module rather than to the application.

Migration 0032 adds **`module_entitlements`**, one row per module, and
**absence means OFF**. A module runs only when its code is present AND it is
entitled: `registry.discover()` answers the first, `entitlement.is_enabled()`
the second, `registry.active()` is the conjunction, and `app.py` mounts that
and nothing else. A module that is not active contributes no routes at all, so
it answers **404 rather than 403** — the absence is structural, and it holds
for a system administrator too.

A module is a **descriptor**, not a directory: `modules/irb_review.py` names
the routers `api/` already defined, so extracting a module system from a
one-module application cost zero file moves and IRB Review's tables stay in
the core chain (`migrations_dir=None`). Consent is the second module and a
deliberate shell — one table, one endpoint — because a module system whose
only module is always present exercises none of its own machinery.

**Two delivery routes, one discovery.** Bundled code ships in the release; an
installed pack lands under `<data dir>/modules/<id>/` and is imported by file
location, never by `sys.path`. Bundled beats installed. A pack that will not
import is skipped rather than fatal.

**One install gateway.** `modules/pack.py::install_module_pack` is the only
way a module's code reaches disk — the fourth gateway beside `llm/client.py`,
`corpus/loader.py` and `record_event`. It refuses a URL install with no pinned
SHA-256, verifies the pin on every install including reinstalls and upgrades,
checks the archive and its layout, and only then replaces anything.
Structural tests forbid every other file in `src/` from unpacking an archive,
writing into the modules directory, or touching `sys.path`. Verified means
"these are the bytes the catalog named", not "this archive is trustworthy";
signing is the next layer and is out of scope, so the trust boundary is
whoever controls the catalog URL.

**Module-owned migrations are a second chain, not a branch** — one
`version_table` per module, run through a single shared alembic env that a
pack may not replace. **Nothing ever drops a module's tables**: disable
unmounts, uninstall removes code, and a module switched back on finds its data
where it left it.

**Uninstall means "stop running this"**, including for a bundled module whose
bytes we cannot delete: a marker takes it out of discovery, nothing mounts,
the endpoints 404 and the screen says "not installed". IRB Review is
`PERMANENT_MODULE` and behaves identically from outside.

**The catalog is a sales surface.** Every module is listed to every
administrator, including ones the institution has not bought; reading the list
is `require_any_module_admin`, every write is `require_system_admin`, and a
listed module that is not entitled is still not mounted. An unowned row is
greyed and its action reads "Add to this install" — presentation only, and
the control stays live, because enabling is what creates ownership. Each row
carries **five** facts, not three: `code_present` and `installable` say what
may be done about a row, `installed` / `enabled` / `availability` what is true
of it. A pack whose migrations refuse is a **422 carrying alembic's own
words** (`activation.ModuleMigrationError`) — install → migrate → entitle
means that failure leaves the module off and the app serving, so a 500 would
be untrue and would send the operator to support instead of to their version
scripts.

**v0.8.2 — The audit trail is scoped by module (2026-09-04, branch
`feat/identity-and-module-roles`).** §22.9 is new; §16.4 and §22.1 amended.
Closes `OPEN-AUDIT-SCOPE`.

Migration 0030 adds **`audit_events.scope`**: a `Module` value, or the literal
`install` for rows no module owns. `audit/log.py::record_event` — the one
sanctioned writer — derives it from the WHOLE event type, so it is never a
parameter and never a per-call-site decision. (It was derived from the prefix
until 2026-09-04; §22.9 has why a prefix was not small enough to be safe.)
`audit/scope.py` holds the table; a structural test scans `src/` by AST and
fails on any event type with no entry, in the same shape as `audit/redact.py`'s payload-key classification
and for the same reason: an unclassified event fails *closed*, and silent
over-restriction is as invisible as silent over-exposure.

Reads filter on it, in `audit/query.py`'s single builder, so browse, summary,
facets and all three export formats inherit the rule by construction. The
router moved off `require_module_admin(Module.IRB_REVIEW)` — where it had been
parked, fail-closed, that same day — back onto `require_any_module_admin()`,
because with the rows tagged the question is no longer who may open the screen
but which rows are theirs. `visible_scopes` never returns `install` for any
combination of module admin roles; only the system tier reaches install-wide
events.

**The chain is untouched.** `scope` is not in `compute_row_hash`'s material,
so 0030 invalidated nothing, and `build_manifest` still verifies the whole
table for every caller — every export shows only permitted rows while
witnessing that the entire log is intact.

**Accepted cost** (product owner, 2026-09-04): a module admin cannot see
install-wide events, including `llm.*` — not even the record of the calls
their own module's reviews made, since the same gateway serves branding vision
calls and the prefix cannot be split without abandoning "scope is the prefix".
If that becomes a real complaint the fix is a third scope (install-config vs
install-identity), not a widening of this one.
**v0.8.2 — Attribution is a snapshot, not a join (2026-09-04, branch
`feat/identity-and-module-roles`).** §16.11 is new; the `--reset-admin` entry
in §16.10 is closed.

Fourteen tables named an actor with a foreign key to `users.id` and nothing
else, which made a user undeletable: `--reset-admin`, the documented
forgotten-password recovery, raised `IntegrityError` on any install where the
admin had used the app, and there was no per-user delete anywhere in the
product for the same reason. **A person could be demoted but never removed.**

The product owner's decision: snapshot the acting identity onto the record at
write time — **id AND display name** — rather than relying on a live foreign
key. Migration 0031 adds a `*_name` column beside every actor id, backfills it
from the `users` rows that exist, and **drops the foreign key from the id**.
Dropped rather than `ON DELETE SET NULL` or `CASCADE`, because all three
things an FK can do on delete are wrong for attribution: RESTRICT is the bug,
CASCADE destroys the review record, SET NULL erases who made it. The id has to
survive the account, and an FK is precisely the claim that it cannot.

Four FKs to `users.id` stay, and the distinction is the design: `user_sessions`,
`user_module_roles.user_id`, `system_admins.user_id` and
`super_admin_grants.user_id` are not attribution — each row IS a live access
grant, and access must not outlive the person. Deleting a user deletes them.

`audit_events.user_name` is covered by the hash chain, appended to the hashed
material only when it has a value so that every row written before the column
existed still verifies. The redacted export pseudonymises it alongside
`user_id` and `user_id_fk`: a display name identifies a person more directly
than the uuid beside it.

**v0.8.1 — A system administrator tier, distinct from module admin
(2026-09-04, branch `feat/identity-and-module-roles`).** §16.2a is new; §16.4
amended.

`is_install_admin` meant "admin of ANY module", so administering one product
conferred authority over the whole install. Three reviews found three
escalations riding on it — the audit export, `AuthSettings.group_map`, and the
`oidc_issuer` swap — and patching each where it surfaced did not stop the next
one arriving, because the gate's name said install and its meaning said
module.

Migration 0029 adds **`system_admins`**: install-scoped, one row per person,
the row IS the tier. Not a `ModuleRole` (there is no module to scope it to,
the same reason super-admin is not one) and not a boolean (a boolean drifts
from what it describes, as `users.role` demonstrates). **Granted, never
derived: holding `irb_review:admin` AND `consent:admin` is still not a system
admin** — the product owner's sentence, and the property three test files
hold at three layers.

`require_install_admin` is replaced, not redefined — renamed so all 36 call
sites in `src/` had to be re-read — counted as
`git grep -o "is_install_admin\|require_install_admin" 1ba2cd1 -- src`, which
is 36 occurrences on 36 lines across 15 files, `src/` only; the whole tree at
that commit is 85 lines across 29 files, the difference being `tests/` and
three frontend references. `require_system_admin()` gates everything
install-wide; `require_any_module_admin()` keeps the old predicate for the one
surface it was right for, the Users screen. Nine call sites were wrong under
the old meaning, ML-pack installation and vendor grants among them. The
waterfall lives on `AuthUser`, so `_must_administer` and
`_authorize_group_map_change` — which ask the same questions from inside route
bodies — get the same answer as the gates. `_authorize_identity_change`
collapses into the tier and `installed_modules()` is deleted; it was a
stand-in, satisfied on a one-module install by exactly the person it meant to
exclude.

**v0.8.0 — Identity: per-module roles, router-level gating, a mock IdP
(2026-09-03, branch `feat/identity-and-module-roles`).** §16 rewritten;
the global `role ∈ {user, admin}` on the user record is gone.

Migration 0028 replaces `users.role` with **`user_module_roles`** (one role
per person per module, `UNIQUE (user_id, module)`) and adds
**`super_admin_grants`** for time-limited vendor elevation.
`Module ∈ {irb_review, consent}`, `ModuleRole ∈ {admin, analyst}`.
Super-admin is deliberately *not* a module role: it is install-wide and
expires, and `expires_at` being NOT NULL makes "forever" unrepresentable
rather than merely discouraged. The grant row *is* the privilege, checked
per request and never cached, so revocation lands on the next request
instead of at next login. Every pre-existing user carries across
(`user` → analyst, everything else → admin — upward, so no upgrade demotes
anyone), verified against a populated database rather than only a fresh one.

**The `reviewer` role is retired, reversing SME ask 4.3 Q2 (2026-08-15).**
That ask had answered "Yes" to a subject-matter reviewer distinct from a
system administrator; the product owner reversed it once the constraint was
put to them. **The consequence, stated rather than discovered: an
institution admin now controls what the model is taught** — knowledge base,
learning loop and example sets are all `require_module_admin(irb_review)`.
It goes back to the SMEs as a decision to revisit, not a bug;
`tests/auth/test_reviewer_role_retired.py` is the record. §16.3.

Access is gated **once per router** rather than once per route: three
declarations (`require_module_member` / `require_module_admin` /
`require_any_module_admin` / `require_system_admin` / `require_super_admin`,
all factories) now cover **74** route decorators, replacing 20 per-route
gates. 404 vs 403 divides on knowledge — no role in a module hides the
module, analyst-in-the-module gets a 403; a **system admin** (§16.6) sees
neither, because the waterfall means there is no module they cannot
administer.
Identity arrives through an **`AuthProvider` seam** yielding one
`ExternalIdentity`, with group→role mapping outside every provider;
`mock` (a real in-process OIDC IdP with its own database, fail-closed behind
`MOCK_IDP_ENABLED`), `oidc`, `local`, and SAML as a reserved slot
deliberately unwritten. `PATCH /users/{id}/role` returns 501 — it wrote a
column that no longer affects access, so a demotion looked like it worked
and did nothing; real grant/revoke is `PUT`/`DELETE
/users/{id}/modules/{module}`, refusing with 409 rather than leaving a
module with no administrator (enforced in `auth/roles.py`, because a
federated login is a second door to the same demotion). New `auth.*` audit
events; **no `auth.superadmin_expired`** — expiry is a clock fact, not an
act, and that is a deliberate deviation from the identity spec §6.

**Whole-branch review, 2026-09-04.** Four things only a view across the whole
branch exposed, all fixed here:

- **The audit trail is scoped by module** (§16.4, §22.9). Gated on
  `require_install_admin()` — admin of *any* module — it let a Consent-only
  admin take a full, un-redacted export of IRB Review's entire trail. It moved
  first to `require_module_admin(Module.IRB_REVIEW)`, which was fail-closed and
  right and left `OPEN-AUDIT-SCOPE`; migration 0030 then gave every row a
  scope, and the surface returned to `require_any_module_admin()` with the rows
  filtered per caller. Both moves are in this revision because the second is
  only safe because of the first — a scope column with the old gate above it
  would have been a column nothing read.
- **One group map, both doors** (§16.5). `auth.dependency._get_or_create_user`
  (bearer) never applied `map_groups`; only the callback did. "A federated
  login is a second door" was therefore true for `mock` and false for `oidc`.
  Both now call `auth.mapping.apply_group_map`.
- **`/api/auth/callback` under `local` returns 501** (§16.7). It used to read
  the caller's own session cookie and mint a fresh one — unlimited session
  renewal without re-authentication, on an unauthenticated route, under the
  provider an unconfigured install actually runs.
- **`auth/bootstrap.py` stopped reading `users.role`** (§16.2). The column is
  never mirrored by `grant_module_role`, so it can say `admin` while
  conferring nothing, and that was enough to keep the bootstrap promotion shut
  on an install with no working administrator.

**Re-review of that fix wave, 2026-09-04.** Three residuals, all closed here:

- **`PUT /api/admin/settings/auth` was the same escalation by another door**
  (§16.5a). Moving the audit trail narrowed the privilege an admin of any
  module holds; it did not close it. `AuthSettings.group_map` is the table
  `apply_group_map` obeys, so an install-wide write to it grants module roles
  wholesale — and since the bearer door now applies the map, on the writer's
  next *request*. The field is now gated per module, both for adding a mapping
  and for removing one; the rest of the group stays install-wide.
- **Applying the group map per request made the last-admin refusal a per-request
  audit write** (§16.5). One wrong `group_map` entry wrote an
  `auth.module_role_lockout_refused` row — each contending on the single
  `audit_chain_head` — on every request that user made. The refusal is now
  recorded when it is news for the `idp` source and every time for a source
  with a person behind it, and the module write lock is taken only on the path
  that actually writes.
- **Session renewal is back, on an honest footing** (§16.8). `POST
  /api/auth/session/renew`: authenticated, sliding `user_sessions.expires_at`
  on a session that is live *now*, thresholded at 7 of the 30 days.
  `/api/auth/callback` stays 501 under `local` — restoring the capability, not
  the accidental mechanism.

Also corrected: `tests/auth/test_legacy_role_column.py`'s structural claim,
which matched nothing in `src/` (§16.2); and two notes placed where the cost
is paid rather than only where the code is — the audit-scope residue in
`api/admin/settings.py` and `api/admin/vendor.py`, and an operator note on
`BOOTSTRAP_ADMIN_EMAIL` in `auth/bootstrap.py` (§16.10).

Also corrected here: the `OPEN-PG` marker's "has never executed" claim,
stale since 2026-08-04 (§22.8); the admin route count, wrong four times and
now enforced by `tests/auth/test_route_count.py` with its counting method
recorded beside it (§16.4); `api/admin/mockidp.py`'s docstring, which claimed
to be a screen that was never built (§16.7); and a known defect recorded
rather than fixed — `--reset-admin` still raises `IntegrityError` on any
install whose admin has actually used the app, because seven pre-0028 tables
FK to `users.id` and none cascade. Its scope is wider than that one command:
there is no per-user delete anywhere in the product, so **a person can be
demoted but never removed** (§16.10). *(Closed the same day by v0.8.2 —
migration 0031 replaced those FKs with attribution snapshots; §16.11.)*

**v0.7.0 — Final SME answer packet applied; review cycle closed
(2026-08-15).** The subject-matter reviewers returned the last answer
packet and confirmed no further input is coming. The three documents
that ran the cycle (review packet, phase roadmap, consolidated
open-question list) were removed; what the answers changed now lives
where each change lives, with the ask number attached.

Two of the answers were defect reports, not ratifications:

1. **§ 46.111 was not being evaluated.** "the tool did not evaluate the
   test protocol for ANY of the .111 criteria." The prior routing walked
   the eight approval criteria for convened submissions only, on a
   reading of §5.9/§5.13 that this document had made plausible. That
   reading is superseded: every review type now walks all eight.
   `limited_irb_review` was split out of `exempt_eligibility` into its
   own check (ask 1.1 Q3) and routes for `exempt` and only `exempt` —
   "If the study is non-exempt, it should never be considered."
2. **No draft stipulations existed.** The determination and letter
   machinery was built but nothing turned a finding into a stipulation.
   `determination/stipulation_drafting.py` now proposes one draft per
   kept finding, deterministically and with no LLM call; the wording
   conventions in `letters/stipulation_conventions.py` are derived from
   four verbatim SME exemplars, which are also pinned as the register
   baseline in `evals/letters/`.

Also landed: **21 CFR 50/56/312/812** pinned under `corpus/cfr_21/` and
injected *alongside* 45 CFR 46 for drug and device review types (ask
2.3 — "in tandem with the HHS regulations"); **per-criterion
false-positive guidance** on all eight § 46.111 checks (ask 2.2, all
eight answered); the **device boundary** rewritten around whether the
device is evaluated for safety/efficacy rather than its labeling status
(ask 1.2); the **learning loop declined** and hard-gated below the
settings layer (ask 4.2); **KB retrieval opened at every stage** with
the never-citable-as-regulation rule untouched (ask 6.1) and past
determinations refused at ingest (ask 6.2); a **reviewer role** distinct
from admin (ask 4.3 — *reversed by the product owner 2026-09-03; see
v0.8.0 above and §16.3*); the **steer cap** raised to 5 and made liftable
(ask 4.1); **dictation off by default** (ask 5.2); the **contrast
override** described in §15.6 (ask 8.2 Q4); and the **retention** scope
narrowed to the review record (ask 8.1). Hard constraint #7 changed —
see §3.3 and §15.6.

**v0.6.0 — Audit trail admin screen + hash chaining built
(2026-08-02, branch `feat/audit-admin-screen`).** New §22: a 9th admin
tab makes the previously write-only `audit_events` table readable,
filterable, chartable, and downloadable (`src/audit/{query,export,
redact}.py` + `src/api/admin/audit.py`), and Alembic 0018 adds hash
chaining (`prev_hash`/`row_hash` columns + singleton
`audit_chain_head`) so the record is tamper-*evident* —
`src/audit/chain.py`. One shared query builder backs both browse and
export so what an analyst sees is exactly what they can download.
Every export (CSV/JSONL/PDF, full or redacted) embeds the chain head
as a witness and self-logs via `audit.exported`. `record_event` is now
enforced as the only sanctioned `AuditEvent` writer (structural test;
`src/api/studies.py`'s six direct-construction call sites converted).
SQLite gained `journal_mode=WAL` + `busy_timeout` to support the
chain's single-row write-lock serialization. Operational fix found by
live smoke test (not the suite): redacted export 500'd with no
explanation when `SETTINGS_ENCRYPTION_KEY` was unset (the developer
default under `make dev`); now a 503 naming the missing variable —
full-mode export is unaffected. Postgres's `lock_head()` branch is
written and reviewed but unexercised (`OPEN-PG`). 900 → 933 tests (+ 1
pre-existing skip).

**v0.5.3 — Stage 4 review-check runner built (2026-06-14).** Phase R5
implemented: Alembic 0014 adds `review_checks` (one row per
submission × check, unique-constrained; dual-vocabulary `outcome`
column) and `findings` (deficiency rows; `severity` major/minor,
`status` pending/accepted/modified/rejected/needs_pi_clarification, the
partial unique index `uq_findings_pending_per_check` enforcing one
pending finding per check). 10 check prompt modules ship v1 from the D1
approved "where to look" guidance (Rossano/Scotti 2026-06-08): the 8
§46.111 criteria checks + `exempt_eligibility` + `expedited_eligibility`
(the last carries an OHRP-categories-not-in-corpus caveat). *Superseded
2026-08-15 — see §5.9 for the routing in force.* The `src/review/`
runner routes by review type, runs one LLM call per check
with one strict retry, and isolates per-check failure (no row +
`review.check_failed` + continue, then raise `ReviewRunnerError` at the
end). Finding dispositions (`src/review/decisions.py`):
accept / modify / reject / needs_clarification; `needs_pi_clarification`
is re-dispositionable, the three terminal statuses are immutable (409 at
the API). The review stage completes — and the determination stage flips
applicable — ONLY when EVERY expected check (per route + `required_docs`)
produced a row AND all are resolved; a partial/failed run does NOT
complete (`checks_missing` surfaced). A `missing_required` /
`missing_conditional` `required_docs` outcome is **advisory** — it
surfaces for the Stage-5 determination (the HITL gate, §3.3 constraint 3)
but does NOT block review completion (DESIGN DECISION; flagged for SME
sign-off as ask D4). §5.8–§5.10 corrected to this implementation; §7
findings annotation updated as-built (no stored `analyst_notes`; the B3
content-free posture); §21.9 R5 emitters marked wired. Run / state /
disposition API under `/api/submissions/{id}/review` (state embedded in
SubmissionDetail) + ReviewPanel frontend. `LLMSettings` gains
`review_provider` / `review_model` (Opus-class default per §6). New
audit events: `review.check_ran`, `review.check_failed`,
`review.run_failed`, `review.required_docs_checked`,
`review.finding_dispositioned`. D1 Q4 (review-check false-positives)
remains OPEN as prompt-iteration input. Tests 434 → 613 (+ 1
pre-existing skip).

**v0.5.2 — Stage 3 triage built + retention re-anchored on study
closure (2026-06-11).** Phase R4 implemented: Alembic 0013 adds
`triage_classifications` (one row per submission, unique-constrained;
LLM result fields + analyst decision fields + Subpart B/C/D booleans)
plus `studies.closed_at` and a composite (status, closed_at) index.
`src/triage/` runner + decisions, the run / state / decision API under
`/api/submissions/{id}/triage` (state also embedded in
SubmissionDetail), and the TriagePanel frontend (shared review
components extracted). §5.8 corrected where the spec predated the
implementation: analyst actions are accept / modify only (modify
requires a catalog reason code); a single classification row carries
the subpart booleans; there is no `needs_review` triage outcome —
unparseable output after one strict retry writes NO row, records
exactly one `triage.run_failed`, and surfaces the failure (asymmetric
with the Stage 2 gates by design); confirmed triage is immutable —
re-classification is an R7 amendment concern; document-requirements
gaps are advisory at Stage 3 (`evaluate_requirements` lifted into
product code under `src/triage/document_requirements.py`, evals
delegate to it) with the `review.required_docs` signal deferred to R5.
Prompt `triage_classifier` v1 (engineering draft; C4/C2/C3 SME policy
from the 2026-06-08 packet encoded; exempt takes precedence when both
exempt and expedited plausibly apply; `# OPEN:` the expedited-review
categories list is not yet in the pinned corpus). §18 rewritten to
closure-anchor semantics per G4 (SME-resolved 2026-06-08, OHRP 45 CFR
46.115(b)): open-study records never purge; orphan LLM blobs keep the
age window; `retention.purged` payloads carry `anchor`;
`POST /api/studies/{id}/close` (409 on double-close) + `study.closed`
event; G4 sub-questions 2–5 remain open with documented defaults.
`LLMSettings` gains `triage_provider` / `triage_model` (Opus-class
default per §6). Shared modules extracted from jurisdictional:
`src/submission_text.py`, `src/llm/parsing.py`. New audit events:
`triage.proposed`, `triage.run_failed`, `triage.classified`,
`study.closed`. Tests 359 → 434 (+ 1 pre-existing skip).

**v0.5.1 — Stage 2 jurisdictional gates built (2026-06-11).** Phase R3
implemented: Alembic 0012 adds `jurisdictional_checks` (one row per
submission × gate, unique-constrained; LLM result fields + analyst
decision fields), `src/jurisdictional/` runner + decisions, the
run / state / decision API under
`/api/submissions/{id}/jurisdictional`, and the JurisdictionalPanel
frontend. §5.13 and §5.14 corrected where the spec predated the
implementation: Stage 2 is a single `submission_stages` row (no
2A/2B/2C sub-stage rows); all three gates always run — an LLM "no" is
not a decision, the analyst short-circuits; `needs_review` is
non-terminal and re-decidable; terminal yes/no decisions are immutable
(409 at the API once decided); `juris.gate_failed` records a per-gate
failure while the run continues; jurisdictional letters are deferred
to R6. Corpus: `corpus/ohrp_guidance/` populated with the three
A2-approved guidance documents; gate keys added to
`check_to_section.yaml` (16 checks); corpus VERSION 0.5.0. Prompts:
gates A/B at v1 (B1-approved), gate C at v2 (corpus-injection fix).
New audit events: `juris.gate_ran`, `juris.gate_failed`,
`juris.gate_decided`, `stage.applicability_activated`; the §21.9
signal emitters are wired (surfaced on each gate run, dispositioned on
each analyst decision).

**v0.5 — Cross-institutional signal substrate (2026-06-10).** New
cross-cutting §21: content-free signal subsystem — the SME-owned
suggestion catalog (`corpus/suggestion_catalog.yaml`), `signal.*`
events riding `audit_events` (no new table), structural enforcement of
the content-free invariant, opaque instance identity, the two-cadence
rule, the consent-gated operator-pull export, and the locked contract
for the future R3/R5/R6 emitter call sites. §3.3 adds a 9th hard
constraint: no protocol content in the signal stream. §7 annotated
with the derived `suggestion_id` columns planned for `findings` /
`jurisdictional_checks` (documented now, no migration) and the
`TelemetrySettings` group + consent record fields. No Stage 2–6
product-logic changes; no emit call is wired into a product path yet
(gated on SME sign-offs B1/B2/D1/E1).

**v0.4 — Operational subsystems landed (2026-05-25).** Most of what was
originally scoped under Phase R8 (auth, admin, settings, retention,
multi-provider LLM, Docker/CI) shipped early in parallel with R2, plus a
new cross-cutting **adaptive institution branding** feature. Stage 2–6
product logic is unchanged. New §§15–20 document the v0.4 subsystems:
§15 branding, §16 auth + users + roles, §17 admin panel + encrypted
settings, §18 retention sweeper + tombstones, §19 multi-provider LLM
gateway, §20 Docker + CI/CD posture. §3.3 (hard constraints) adds an
8th constraint: brand kits are drafts until confirmed; server re-runs
WCAG-AA on confirm.

**v0.3 — Study layer + 7-type triage + RNI (2026-05-19).** Study became
the top-level entity; Submissions are children. 12 document kinds
tracked at intake. Triage expanded from 3 pathways to 7 review types
(Exempt; Expedited Other/Drug/Device; Convened Other/Drug/Device).
`corpus/document_requirements.yaml` matrix added. "Adverse Event"
replaced by "RNI" (Reportable New Information) per SME Rossano. No
stage logic changes; data model + vocabulary update.

**v0.2 — System Rebuild (2026-04-30).** Realigned around the canonical
6-stage IRB workflow (Intake → Jurisdictional Determinations → Triage →
Review → Determination → Post-Approval). The original linear-pipeline
architecture in §4 has been replaced with an applicability-tagged stage
model documented in §4 (revised) and §5.13 (Flexibility & Conditional
Flow). Post-approval oversight (continuing review, amendments, adverse
events) moved out of the *Deferred* list — now in advisory scope.
Frontend re-architected: Jinja templates retire; React + Vite + TS +
Tailwind + shadcn/ui app under `frontend/`. Regulatory corpus refresh
moved to an [eCFR MCP](https://github.com/1102tools/federal-contracting-mcps/tree/main/servers/ecfr-mcp)-driven
maintenance flow — local section-keyed corpus stays canonical at runtime.
See §14.

**v0.1 — Initial design (2026-04-25).** Phases 1–3 plan and constraints.
Captured in git history; sections marked *(superseded)* below remain for
context but are not the current design.

## 1. Problem Statement

IRB analysts spend large amounts of time on submissions that are incomplete, internally inconsistent, or fail simple regulatory checks. The first pass of review is mechanical: confirm the application is fully populated, confirm it agrees with the protocol, classify the review pathway, and walk the regulatory criteria. This system automates that first pass and presents a structured workspace where the analyst confirms, modifies, or rejects each finding.

The system is advisory, not determinative. Every finding traces back to specific document text and specific regulatory text. The analyst owns the final determination.

## 2. Users

Primary user: IRB analyst. Operates the system end to end. Reviews findings, accepts or modifies them, exports the report, sends queries to the PI.

Secondary user: Principal Investigator. Uses the system for self-check before submission. Same backend, narrower UI. Out of MVP.

## 3. Scope

### 3.1 In MVP

- Human-subjects research only (45 CFR 46).
- Single institution, single IRB.
- Two input documents per submission: protocol and IRB application; plus
  amendment / continuing-review / adverse-event submissions linked to a
  parent study.
- All six stages from IMG_6081.png in scope **as advisory tooling**:
  intake, jurisdictional determinations, triage, pathway-specific review,
  determination outcome (with PI revision loop for Contingent), and
  post-approval oversight.
- Output: structured findings report + draft determination letters
  (analyst-confirmed before issuance) + post-approval timeline.
- Regulatory corpus: 45 CFR 46 + selected OHRP guidance documents pinned
  to a specific version. Refresh via eCFR MCP (§14).
- PHI de-identification at ingest.

### 3.2 Deferred

- IND/IDE submissions (21 CFR 50/56/312/812). SMEs are engaged but the
  regulatory surface doubles. Phase the work.
- Subparts B, C, D **deep checklists** beyond applicability detection
  (the applicability flags themselves ship in MVP).
- Multi-IRB reliance, COI, CITI verification.
- PI self-check UI.
- Multi-institution / multi-IRB tenancy.
- Real-time collaboration features.
- Runtime LLM access to MCP tools (the corpus refresh is the only MCP
  path; see §14).

### 3.3 Hard Constraints

Numbered 1–9; the CLAUDE.md "Hard constraints" list mirrors this
itemization 1:1.

1. **No hallucinated regulatory citations.** Every cited section ID must
   exist in the pinned local corpus and resolve to real text. The eCFR
   MCP is a refresh tool, not a runtime citation source.
2. **No finding without paired evidence:** source document excerpt and
   regulatory section.
3. **No automated determination.** Every finding, classification, and
   letter is advisory pending analyst confirmation.
4. **All LLM calls logged** with input, output, model, **provider**,
   prompt version, and the regulation sections fed in. The v0.4
   multi-provider gateway logs the provider variant (anthropic_direct,
   anthropic_bedrock, anthropic_vertex, openai_direct, azure_openai) on
   every row. Vision calls (branding extraction) follow the same audit
   path.
5. **Vocabulary discipline:** use IRB terminology (exempt, expedited,
   convened, minimal risk, greater than minimal risk, RNI). Do not use
   informal categories like "no risk" or "high risk" or the deprecated
   "Adverse Event" anywhere in the UI or output.
6. **Letters are drafts until confirmed.** Letters are drafted, never
   auto-issued.
7. **Brand kits are drafts until confirmed (v0.4).** The setup wizard at
   `/admin/brand` writes `brand_kit_versions` rows with `confirmed_at =
   null`. The server re-runs WCAG-AA on confirm and refuses any kit with
   failing tokens — unless an admin sends an explicit, reasoned override,
   which is audited as `brand.contrast_override` with the measured ratios
   (SME ask 8.2 Q4, 2026-08-15). See §15.6.
8. **Stage applicability is recorded** (`applicable` / `not_applicable` /
   `skipped` / `pending`) so the audit trail distinguishes "we evaluated
   this and it doesn't apply" from "we didn't get to it" (§5.13).
9. **No protocol content in the signal stream (v0.5).** `signal.*`
   telemetry events and the export bundle carry only catalog IDs, enum
   codes, integer counts, and hash/opaque references — never document
   text, excerpts, finding prose, analyst notes, or PHI. Enforced by
   schema + structural tests (§21.4), not prompt discipline.

### 3.4 What "IRB Application" Means

There are two distinct IRB submission models in US institutions, and the system must be designed against the right one.

**Huron/Click model** (Northwestern, Vanderbilt, UC Davis, MSU, FSU, dozens more): The submission is an eIRB smart form plus attached documents. The smart form contains structured metadata (PI, department, funding, locations, populations as form fields). The substantive narrative is in attached documents — the protocol (sponsor-authored or institution-authored using HRP-503), consent forms, recruitment materials, etc. Note: HRP-503 is a *protocol* template, not the application. The application is the smart form.

**Smart-form-only model** (SJSU IRB Mentor, some Cayuse and IRBNet deployments): Everything is in the online smart form. Protocol content lives inside the form rather than as an attached narrative document. PDFs only exist as exported previews of smart-form responses.

For MVP, the system parses two inputs per submission:

1. The protocol (PDF or DOCX, sponsor-authored or institution-authored)
2. The IRB application, in whatever form the institutional partner provides — a smart-form PDF export, a Word/PDF application form, or an eIRB record export

The application schema is institution-specific. The system must be designed against the institutional partner's actual application, not against HRP-503. HRP-503 is useful only as a *protocol* fixture.

## 4. Architecture Overview

Six-stage workflow per IMG_6081.png. Not an agentic system. Each stage is
deterministic in flow; LLM calls fill defined slots within stages. Stages
are **applicability-tagged** — not every submission visits every stage
(see §5.13).

```
Stage 1 — Intake
  Submission Received → Administrative Pre-Screen
  (parse + de-identify + completeness/format check)
                │
                ▼
Stage 2 — Jurisdictional Determinations
  Gate A: Is it research?         (§ 46.102(l))
  Gate B: Human subjects?         (§ 46.102(e))
  Gate C: Institution engaged?    (OHRP guidance)
  Any "No" → draft determination letter, short-circuit downstream stages
                │
                ▼
Stage 3 — Triage & Classification
  Determine review level (Exempt | Expedited | Full Board)
  Subpart B/C/D applicability flags
  HITL gate: analyst confirms classification
                │
                ▼
Stage 4 — Review
  Pathway-specific:
    Exempt        → staff determination
    Expedited     → chair / designated member
    Full Board    → convened meeting + § 46.111(a)(1)–(7), (b) walk
  Findings workspace: accept | modify | reject | needs PI clarification
                │
                ▼
Stage 5 — Determination
  Outcome: Approved | Contingent | Deferred | Disapproved
  Contingent → PI revision-stipulation loop (analyst marks adequate/inadequate)
  Draft determination letter (analyst confirms before issuance)
                │
                ▼
Stage 6 — Post-Approval Oversight
  Continuing Review · Amendments · Adverse Events
  (each links to parent submission via parent_submission_id)
```

**HITL gates** appear at multiple stages: extraction confirmation in Stage 1
(when field-extraction lands), gate decisions in Stage 2, classification
in Stage 3, finding dispositions in Stage 4, outcome decision in Stage 5,
event dispositions in Stage 6. The analyst owns every transition; the
system drafts, never issues.

**Stage applicability** is first-class. A "Not Research" decision at
Stage 2 short-circuits Stages 2B, 2C, 3, 4 to `not_applicable` and routes
Stage 5 directly to outcome `not_research`. Audit log records the
short-circuit; analyst can override. See §5.13 for full rules.

## 5. Component Breakdown

### 5.1 Document Ingest

Accepts PDF and DOCX. Stores original encrypted at rest. Original is never sent to an LLM.

### 5.2 Parsing Layer

Primary: Docling. Produces structured representation with sections, tables, headers.

Fallback: Claude vision for regions where Docling reports low confidence. Self-hosted Qwen-VL is deferred unless cost or PHI policy forces it.

Routing logic operates per region, not per document. A single failed table does not require running vision over the whole protocol.

Critical test case: Schedule of Assessments tables. These span pages, contain merged cells, and use footnoted symbols. Build the test harness around these before trusting anything else.

### 5.3 PHI De-identification

Two stages. Original document is preserved; a parallel de-identified working copy becomes the canonical artifact for all LLM operations.

Stage 1: Presidio + custom rules. Removes the 18 HIPAA identifiers. Fast, deterministic, runs locally.

Stage 2: LLM verification pass on the Presidio output. Tightly scoped prompt: "Identify any remaining personal identifiers in this text." Uses a model under BAA if PHI residue is possible at this stage; otherwise can use any provider.

Most protocols contain little to no PHI. The risk is in attached materials: investigator brochures, sample CRFs with realistic data, prior study reports. Tag attachment types at upload so the heavy de-id pass runs only where needed.

### 5.4 Regulatory Corpus

Section-keyed markdown, not vector RAG. Each regulation and guidance document is parsed once into files keyed by section ID:

```
corpus/
  cfr_45_46/
    46_101.md
    46_102.md
    ...
    46_111.md
    ...
  ohrp_guidance/
    expedited_review_categories_2024.md
    ...
```

Every file has frontmatter with the section ID, citation format, version pinned, and source URL.

A separate file `check_to_section.yaml` maps each enumerated review check to the regulatory sections it depends on. This mapping is built by hand with the IRB SME. It is the actual product knowledge.

```yaml
risks_minimized:
  citations:
    - 45_CFR_46.111(a)(1)
    - 45_CFR_46.111(a)(2)
  description: |
    Risks to subjects are minimized by using procedures consistent
    with sound research design and by using procedures already being
    performed for diagnostic or treatment purposes.
```

At inference, the runner reads the mapped sections and feeds them to the LLM for that specific check. No top-k vector lookup. No hidden retrieval logic.

### 5.5 Field Extraction

Two parallel extractors: one for the protocol, one for the IRB application. Each produces a structured representation matching a defined schema. The two schemas are *different* and modeled on different sources.

**Protocol schema** (initial set, expand with SME):
- Title, version, date
- Investigator and site list
- Study design, phase, type
- Population (inclusion, exclusion, sample size)
- Procedures (intervention, comparator, schedule)
- Risks (physical, psychological, social, economic, legal)
- Benefits
- Consent process
- Data handling (storage, retention, sharing)
- Vulnerable population indicators

The protocol schema is informed by both sponsor-authored protocols (ClinicalTrials.gov fixtures) and institution-authored protocols (HRP-503 fixtures). These have different structures but cover the same content.

**IRB application schema**: defined by the actual application form used by the institutional partner. The schema is institution-specific. SJSU's smart-form export is a useful *reference structure* but not a substitute for the partner's real form. **Required dependency: obtain the institutional partner's actual application form before this component can be built.**

If the partner uses an eIRB system (Click, IRBNet, Cayuse, IRB Mentor, RAMP), the system needs an export format it can parse — typically a PDF preview or printable view of the smart form. This needs to be confirmed during phase 0.

### 5.6 Completeness Check

For each required application field, determine:
- Filled: yes / no / partial.
- If not filled: does the protocol contain content that would populate it?

Output finding format:
```
field: data_storage_plan
status: empty
protocol_evidence: "Section 9.2 describes REDCap storage with AES-256."
suggested_action: "Send PI completeness query, or pre-fill from protocol."
```

### 5.7 Consistency Check

For each field present in both documents, determine if they agree. Disagreement types:
- Direct contradiction (sample size 50 in protocol, 100 in application)
- Scope mismatch (protocol describes broader procedures than application)
- Missing in one document
- Different terminology that may or may not mean the same thing (LLM judgment with citation required)

This is the highest-value automation in the MVP. Build it well.

### 5.8 Triage Classification

Seven review types (v0.3 taxonomy): `exempt` (46.104) /
`expedited_other` / `expedited_drug` / `expedited_device` (46.110) /
`convened_other` / `convened_drug` / `convened_device`.

Runner semantics (v0.5.2, `src/triage/runner.py`): one LLM call
proposes the review type, the Subpart B/C/D booleans, a verbatim
evidence excerpt, reasoning, and a confidence level — all on a
**single** `triage_classifications` row per submission (the subpart
flags live as booleans on that row, not as separate findings). The
pinned regulation text (§46.104, §46.110, and the Subpart B/C/D
applicability sections — 11 sections, keyed off
`check_to_section.yaml`) is corpus-injected into the prompt
(`triage_classifier` v1; C2/C3 institutional policy encoded; exempt
takes precedence when both exempt and expedited plausibly apply;
`# OPEN:` the expedited-review categories list is not yet in the
pinned corpus, so category membership cannot be text-verified).
Malformed output gets one strict retry; there is **no `needs_review`
triage outcome** — a classification row without a review type is
meaningless, so after a second parse failure NO row is written,
exactly one `triage.run_failed` audit event records the failure, and
the error is surfaced to the analyst (deliberately asymmetric with the
Stage 2 gates, where `needs_review` is itself a meaningful result —
§5.14). A successful run records `triage.proposed`.

Subpart applicability detection (pregnant women / fetuses / neonates
(B), prisoners (C), children (D)) rides the same call. Subpart-specific
checklists deferred to v2; the flag is the MVP deliverable.

Decision semantics (v0.5.2, `src/triage/decisions.py`): the analyst
**accepts** the proposed type or **modifies** it to a different one —
those are the only two actions; modify requires a reason code from the
SME-owned catalog. Confirming records `triage.classified` (plus the
content-free dispositioned signal, §21.9) and activates the review
stage. A confirmed triage is **immutable** — re-classification after
confirmation is an R7 amendment concern, not a re-decision (409 at the
API).

Document-requirements gaps are computed at Stage 3 as **advisory**
context for the analyst: `evaluate_requirements`
(`src/triage/document_requirements.py`, reading the SME-owned
`corpus/document_requirements.yaml`) is product code; the eval harness
delegates to the same function so the two cannot drift. As of R5 the
same `evaluate_requirements` call backs the deterministic Stage 4
`required_docs` check, which surfaces the `review.required_docs` signal
(§5.9); the Stage 3 surfacing remains advisory context.

Analyst gate is mandatory here (§3.3 constraint 3). The classification
determines which downstream checklist runs.

### 5.9 Checklist Runner

`src/review/runner.py` + `src/review/routing.py`. The runner routes by the
**confirmed** triage review type. The route map in `review.routing.ROUTING`
is the single source of truth.

**CHANGED 2026-08-15 (SME ask 1.1).** Through v0.6 this section said the
eight § 46.111 checks were convened-only, and the runner implemented that.
The SME reported it as a defect: "the tool did not evaluate the test protocol
for ANY of the .111 criteria ... the tool should be evaluating every single
submission against the IRB criteria for approval at 45 CFR 46.111." The
earlier text is superseded, not amended — every review type walks all eight.

- **The 8 §46.111 approval-criteria checks run for EVERY review type**, in
  (a)(1)–(7) + (b) order: `risks_minimized`, `risks_reasonable_to_benefits`,
  `equitable_selection`, `informed_consent`, `documentation_of_consent`,
  `data_monitoring`, `privacy_confidentiality`,
  `vulnerable_populations_protections` (the last carries the §46.111(b)
  additional-safeguards criterion).
- **exempt** → additionally `exempt_eligibility` and `limited_irb_review`.
  The second runs for `exempt` and only `exempt`, per the SME: "the only time
  our tool needs to evaluate for whether limited IRB review is required is
  when the study meets one of the exempt categories ... If the study is
  non-exempt, it should never be considered." Where limited IRB review IS
  required and its elements are absent, that is a **major** finding.
- **expedited_other / expedited_drug / expedited_device** → additionally
  `expedited_eligibility`. (Escalation of an expedited submission to the
  convened board remains an analyst action, not a consequence of the runner.)
- **convened_other / convened_drug / convened_device** → the eight checks.
- **ALL review types** additionally run the deterministic `required_docs`
  check (not LLM-backed; not in the route map — it always runs).
- **Drug and device review types** additionally receive the FDA citations
  mapped in `corpus/check_to_section.yaml` under `fda_citations` — 21 CFR
  56.111 (the mirrored approval criteria), 21 CFR 50.20/.25/.27 on the two
  consent checks, and 21 CFR 312 or 812 by framework. These ride ALONGSIDE
  45 CFR 46, never instead of it (ask 2.3).

Each LLM-backed check is a discrete call with the check definition, the
mapped regulatory sections (full text, corpus-injected — never embedded
in the prompt), the assembled submission text, and a required output
schema: `outcome`, `finding_text`, `evidence_excerpt`, `reasoning`,
`confidence`. Each check upserts one `ReviewCheck` row; a failing
outcome (`fail_major` / `fail_minor`) spawns one pending `Finding`.

**Dual-vocabulary `outcome` column.** For LLM-backed checks the column
holds `ReviewOutcome` values (`pass` / `fail_major` / `fail_minor` /
`not_applicable`). For the single `required_docs` row it holds the
required-docs vocabulary (`complete` / `missing_required` /
`missing_conditional`). Consumers MUST branch on `check_id` — never parse
`outcome` as one enum across all rows.

Validation: any cited section ID must exist in the corpus; a finding
without paired evidence + citation is rejected. **Per-check failure
isolation:** a check whose output cannot be parsed after one strict
retry (or whose provider call raises) writes NO `ReviewCheck` row,
records a `review.check_failed` audit event, and the run CONTINUES
through the remaining checks; if any check failed, `run_review` raises
`ReviewRunnerError` at the very end. Pre-flight/assembly failures record
one `review.run_failed` and raise immediately.

**Advisory required-docs.** A `missing_required` / `missing_conditional`
`required_docs` outcome surfaces (`review.required_docs` signal) but does
NOT block review completion — the gap is surfaced for the Stage-5
determination, which is itself the HITL gate (§3.3 constraint 3). This is
a deliberate design decision; it is flagged for SME confirmation as ask
ask 1.3 of the 2026-08-15 SME answer packet, which confirmed
"Surface, not block".

**Completion.** The review stage completes — and the determination stage
flips `applicable` (`stage.applicability_activated`) — ONLY when EVERY
expected check for the confirmed review type (the route + `required_docs`)
produced a `ReviewCheck` row AND all are resolved. A partial/failed run
(any check missing a row) does NOT complete; `checks_missing` is
surfaced and the analyst can re-run to evaluate the missing criteria.

### 5.10 Findings Workspace

State machine per finding (v0.5.3, `src/review/decisions.py`):
- `pending` (system generated, not yet dispositioned)
- `accepted` (analyst confirmed as-is — terminal, immutable)
- `modified` (analyst edited the finding text via `modified_text` and/or
  severity — terminal, immutable)
- `rejected` (analyst dismissed the finding — terminal, immutable)
- `needs_pi_clarification` (analyst flagged for PI query — **NON-terminal**:
  once the PI answers, the analyst re-dispositions to accept / modify /
  reject; mirrors the Stage 2 gate's `needs_review` carve-out)

Analyst actions: `accept` / `modify` / `reject` / `needs_clarification`.
`accept` changes no text/severity; `modify` requires non-empty
`modified_text` and may set a new severity; `reject` and
`needs_clarification` change no text. A reason code (catalog-validated) is
required for modify / reject / needs_clarification, optional for accept.
Re-dispositioning a terminal finding raises `FindingAlreadyDecidedError`
(409 at the API). Each disposition records `review.finding_dispositioned`
(content-free — enum fields + IDs only, never the finding prose) plus the
content-free dispositioned signal (§21.9).

Analyst works through items in any order. UI shows source document
highlights and regulatory text alongside each finding.

### 5.11 Report Generation

Templated output. Includes:
- Submission identifiers
- Triage classification (analyst-confirmed)
- Findings grouped by category and severity
- Each finding with status, evidence, citation
- List of completeness queries to send to PI
- Audit summary (model versions, prompt versions, corpus version, timestamps)

Format: DOCX primary, PDF secondary.

### 5.12 Audit Log

Every LLM call records: timestamp, user, submission ID, prompt version, model, input (de-identified), output, regulation sections referenced, latency, token counts.

Without this log, no IRB office will adopt the system. Build it from day one. Do not retrofit.

### 5.13 Flexibility & Conditional Flow

Stages are not a rigid pipeline. Each submission carries a per-stage record
in `submission_stages` with one of four applicability states:

- `pending` — stage has not been entered yet.
- `applicable` — in scope; running, complete, or awaiting analyst.
- `not_applicable` — short-circuited by an upstream decision (system
  auto-marks; analyst can override).
- `skipped` — analyst explicitly opted out (PI withdrew, study closed,
  etc.).

**Short-circuit rules** (deterministic; the Stage 2 rules are encoded
in `src/jurisdictional/decisions.py` (v0.5.1), the rest in
`src/pipeline.py`):

- Stage 2 is a **single** `submission_stages` row (v0.5.1) — Gates
  A/B/C are rows in `jurisdictional_checks`, not 2A/2B/2C sub-stage
  rows. The short circuit fires on the *analyst's* confirmed "no"
  (`juris.gate_decided`), never on a raw LLM result, and each
  short-circuited stage row records `short_circuit_source_event_id`
  pointing at the triggering audit event.
- Stage 2 Gate A decided "No" → Stages 3, 4, 6 → `not_applicable`;
  Stage 5 outcome `not_research`.
- Stage 2 Gate B decided "No" → Stages 3, 4, 6 → `not_applicable`;
  Stage 5 outcome `nhsr`.
- Stage 2 Gate C decided "No" → Stages 3, 4, 6 → `not_applicable`;
  Stage 5 outcome `not_engaged`.
- All three gates decided "Yes" → Stage 2 complete; Stage 3 →
  `applicable` (`stage.applicability_activated`) (v0.5.1).
- Stage 3 → any review type → Stage 4 runs the eight § 46.111 checks,
  plus that pathway's own eligibility check. Superseded 2026-08-15: this
  used to route exempt and expedited submissions to their eligibility
  check alone. See §5.9.
- Stage 5 → Disapproved → Stage 6 `not_applicable`.
- Stage 5 → Approved or Contingent (after revisions adequate) → Stage 6
  `applicable`, stays open for the lifetime of the study.

**Analyst overrides** any short-circuit. Override creates an
`audit_events` row with `event_type = stage.applicability_override` and
prior + new state in the payload.

### 5.14 Jurisdictional Gate Runner (Stage 2)

Three LLM-backed checks. Each gate has a versioned prompt under
`src/llm/prompts/jurisdictional_*.py`, receives the pinned regulation
text injected via `corpus.loader` (Gate C additionally gets
`OHRP_GUIDANCE_engagement`), and produces a result with paired
evidence + citation. **All three gates always run** (v0.5.1) — the
runner does not chain conditionally, because an LLM "no" is not a
decision; only the analyst short-circuits (§5.13):

| Gate | Citation anchor | Stage 5 outcome on confirmed "No" |
|------|-----------------|-----------------------------------|
| A: Is it research? | 45 CFR 46.102(l) | `not_research` |
| B: Human subjects? | 45 CFR 46.102(e) | `nhsr` |
| C: Institution engaged? | OHRP "Engagement of Institutions" guidance | `not_engaged` |

Runner semantics (v0.5.1, `src/jurisdictional/runner.py`): assembled
submission text is budgeted at 400k chars with an explicit truncation
marker; malformed LLM output gets one strict retry, then the gate
records `needs_review`; a per-gate failure records a
`juris.gate_failed` audit event and the run **continues** through the
remaining gates, raising at the end. Re-runs replace undecided or
`needs_review` checks (resetting analyst fields on `needs_review`);
gates carrying a terminal analyst decision are immutable and refuse a
re-run.

Decision semantics (v0.5.1, `src/jurisdictional/decisions.py`): the
analyst accepts, overrides, or defers (`needs_clarification`) each
gate. Terminal decisions (yes/no) are immutable — a re-decision (or a
re-run of a decided gate) is refused with **409** at the API.
`needs_review` is explicitly non-terminal: re-decidable after a
clarification + re-run cycle. Overrides require a reason code from the
SME-owned catalog; free-text reasons are deliberately not accepted
(OPEN: SME asks B3).

Jurisdictional determination letters are **deferred to R6** (v0.5.1)
alongside the rest of letter drafting — Stage 5 stays applicable after
a short circuit so the outcome letter (`not_research.md`, `nhsr.md`,
`not_engaged.md` from `src/letters/templates/`) is drafted there.
Letters are drafts only. The analyst confirms before any letter is
exported or sent.

### 5.15 Determination Workflow (Stage 5)

State machine over outcome:

```
              Approved ─────────────► Approval Letter
             /
Decision ── ─ Contingent ──► Stipulations ──► PI Revisions ──► Adequate? ─ Yes ─► Approved
             \                                                  └ No ─────► back to PI
              Deferred ──┐
              Disapproved ┴──────────► Returned-to-PI Letter
              Not Research / NHSR / Not Engaged (from Stage 2 short-circuit)
```

`src/determination/workflow.py` encodes the transitions. Stipulations are
tracked individually; each stipulation maps to a regulatory citation. The
`src/letters/generator.py` module assembles the letter from a Markdown
template plus deterministic citations from `corpus.loader` plus
LLM-generated prose smoothing (small slot; never citations).

### 5.16 Post-Approval Oversight (Stage 6)

Three event types, each linked to the parent submission via
`parent_submission_id`:

- **Continuing Review** — periodic re-approval. Surfaces regulatory drift
  via the corpus version pinned at original approval
  (`approved_against_corpus_version`).
- **Amendment** — change to an approved protocol. Re-runs only the
  affected check(s) — e.g. consent-form amendment re-runs
  `informed_consent` + `documentation_of_consent` checks.
- **Adverse Event** — analyst-driven intake; system classifies severity
  (minor / serious / unanticipated) and surfaces the corresponding
  reporting checklist.

Each event is its own submission with the parent linkage. Stage 6 stays
`applicable` for the lifetime of the approved study.

## 6. Tech Stack

- Language: Python 3.12, type hints throughout.
- Backend: FastAPI + Pydantic v2.
- ORM: SQLAlchemy 2.0 + Alembic.
- Database: SQLite for local development, Postgres for deployed environments.
- Storage: local filesystem for MVP, S3-compatible for production.
- Queue: FastAPI BackgroundTasks for MVP. Migrate to Arq or RQ when retry semantics matter.
- LLM: Anthropic Claude API. Sonnet for most calls. Opus for triage classification and 46.111 checklist (the highest-stakes reasoning).
- Parsing: Docling primary, Claude vision fallback per region.
- De-identification: Microsoft Presidio + custom rules + LLM verification pass.
- Frontend: server-rendered Jinja templates + HTMX. No SPA. No React. Build speed matters more than client interactivity for the MVP.
- Auth: simple session auth (FastAPI Users or starlette sessions). SSO deferred.
- Environment: Nix flake for reproducibility.
- Testing: pytest + pytest-asyncio. Fixture set of 5 to 10 real or realistic protocols held in a private fixtures directory.

## 7. Data Model (initial sketch)

```
submissions
  id, created_at, analyst_id, status, triage_classification,
  triage_confirmed_at, corpus_version

documents
  id, submission_id, kind (protocol|application|attachment),
  filename, original_path_encrypted, deidentified_path,
  parsed_json_path, parse_status

extracted_fields
  id, submission_id, source_kind, field_name, field_value,
  source_excerpt, source_page, confidence

review_checks                            # as-built v0.5.3 / Alembic 0014
  id, submission_id, check_id, outcome, evidence_excerpt,
  reasoning, confidence, citation_section_id, llm_call_id,
  prompt_version, created_at
  # one row per (submission, check) — unique. DUAL-VOCABULARY `outcome`:
  #   LLM checks -> pass|fail_major|fail_minor|not_applicable;
  #   required_docs row -> complete|missing_required|missing_conditional.
  # Branch on check_id; never parse `outcome` as one enum across all rows.

findings                                  # as-built v0.5.3 / Alembic 0014
  id, submission_id, check_id, review_check_id, severity (major|minor),
  status (pending|accepted|modified|rejected|needs_pi_clarification),
  finding_text, evidence_excerpt, evidence_doc_id,
  citation_section_id, llm_call_id, modified_text,
  analyst_reason_code, analyst_user_id, analyst_decided_at
  # partial unique index uq_findings_pending_per_check: one PENDING
  # finding per (submission, check). NOTE: the pre-R5 §7 sketch listed an
  # `analyst_notes` free-text column — DROPPED in the as-built table for
  # the B3 content-free posture (no free-text analyst notes). `modified_text`
  # (the analyst's replacement finding text) covers the edit need and stays
  # local; it never enters the signal stream.

llm_calls
  id, submission_id, timestamp, prompt_version, model,
  input_hash, output_hash, sections_referenced,
  latency_ms, input_tokens, output_tokens, status

audit_events
  id, timestamp, user_id, submission_id, event_type, payload

submission_stages
  id, submission_id, stage_name (intake|jurisdictional|triage|review|
  determination|post_approval), applicability (pending|applicable|
  not_applicable|skipped), reason_text, entered_at, completed_at,
  short_circuit_source_event_id (FK to audit_events for traceability)

jurisdictional_checks
  id, submission_id, gate (A|B|C), result (yes|no|needs_review),
  evidence_excerpt, citation_section_id, llm_call_id, analyst_decision,
  analyst_decided_at, finding_text

determinations
  id, submission_id, pathway (exempt|expedited|full_board),
  pathway_category, outcome (approved|contingent|deferred|disapproved|
  not_research|nhsr|not_engaged|null),
  decided_at, decided_by_user_id, rationale_text, letter_id

stipulations
  id, determination_id, ordinal, text, citation_section_id, status
  (pending|addressed|withdrawn), addressed_in_revision_id

revisions
  id, submission_id, parent_revision_id, submitted_at, pi_response_text,
  document_ids (json), analyst_review_status (pending|adequate|inadequate),
  analyst_reviewed_at

determination_letters
  id, determination_id, template_id, generated_text, generated_at,
  generated_by (system|analyst), confirmed_at, confirmed_by_user_id,
  exported_path

post_approval_events
  id, submission_id, kind (continuing_review|amendment|adverse_event),
  occurred_at, reported_at, severity (na|minor|serious|unanticipated),
  document_ids (json), analyst_disposition_text, status
```

Existing `submissions` gains `current_stage` (denormalized — UI
convenience), `parent_submission_id` (amendments / CRs / AEs link to
parent), `latest_determination_id`, `approved_against_corpus_version`.

Hashes for input and output rather than full text in `llm_calls` if storage becomes a concern; keep the full text addressable in object storage with the hash as the key.

**v0.5 annotation — `suggestion_id` is COMPUTED at emit time, NOT a
stored column (corrected as-built v0.5.3).** The earlier sketch
anticipated a derived `suggestion_id` column shipping with the R3/R5
migrations. Both as-built migrations chose otherwise: R3 (Alembic 0012,
`jurisdictional_checks`) and R5 (Alembic 0014, `review_checks` /
`findings`) store **no** `suggestion_id` column. The emitter derives the
ID at emit time (`review.check.{check_id}` from a `ReviewCheck.check_id`;
the gate's suggestion ID from `jurisdictional_checks.gate`) and writes it
only into the `signal.*` event payload (§21), which joins back to its
product row via the existing `submission_id` + `check_id` / `gate`. No
column was added.

**v0.5 annotation — telemetry settings.** Runtime signal controls live
in the encrypted settings store (§17) as the `TelemetrySettings`
group, not in a table of their own: `export_enabled`,
`data_rights_consent`, plus the consent record fields
(`consent_recorded_by`, `consent_recorded_at`,
`consent_clause_version`) and the opaque `instance_id`. Consent fields
are settable only via `POST /api/admin/signal/consent`; `instance_id`
is written only by `telemetry.instance.get_instance_id`. See §21.5 and
§21.7.

## 8. Project Layout

```
irb_prereview/
  pyproject.toml
  flake.nix
  README.md
  CLAUDE.md                  # short orientation doc for Claude Code
  design.md                  # this document
  alembic/
  src/
    irb_prereview/
      __init__.py
      app.py                 # FastAPI entrypoint
      config.py
      db/
        models.py
        session.py
      ingest/
        upload.py
        storage.py
      parsing/
        docling_parser.py
        vision_fallback.py
        schedule_tables.py   # special handling
      deidentify/
        presidio_pass.py
        llm_verification.py
      corpus/
        loader.py
        check_mapping.py
      extraction/
        protocol_extractor.py
        application_extractor.py
        schemas.py
      checks/
        completeness.py
        consistency.py
        triage.py
        runner.py
        cfr_46_111.py
      findings/
        models.py
        workspace.py
      report/
        generator.py
        templates/
      audit/
        log.py
      llm/
        client.py
        prompts/
      web/
        routes.py
        templates/
        static/
  tests/
    fixtures/
      protocols/                          # gitignored binaries, README + checksums tracked
        README.md                         # source URLs, NCT numbers, role of each file
        CHECKSUMS.txt
        # Sponsor-authored (ClinicalTrials.gov):
        #   NCT04650555_BIO300.pdf        # clean Phase 1, parser baseline
        #   NCT04965181_iQuitMindfully.pdf # behavioral RCT, COVID amendments
        #   NCT02561156_TAK653.pdf        # heavily amended drug trial, parser stress test
        # Institution-authored:
        #   HRP-503_general_UCDavis.docx
        #   HRP-503_records_UCDavis.docx
      applications/                       # gitignored binaries, README + checksums tracked
        README.md
        CHECKSUMS.txt
        # Reference structures:
        #   SJSU_sample_populated.pdf     # gold-standard populated smart-form export
        #   SJSU_blank.pdf                # empty smart-form export
        # Required for phase 4:
        #   institutional_partner_form.{pdf,docx}
      paired_submissions/                 # built with SME, ground-truth findings
        submission_001/
          protocol.pdf
          application.pdf
          ground_truth.yaml               # known findings for assertion
      expected_outputs/
    parsing/
    deidentify/
    checks/
    integration/
  corpus/
    cfr_45_46/
    ohrp_guidance/
    check_to_section.yaml
    VERSION
```

## 9. Test Fixtures

Fixtures are the substrate the system is judged against. They are committed by reference (URL + checksum), not by binary, so the team can reproduce them and the repository stays clean.

### 9.1 Protocol Fixtures (Phase 1 Onwards)

Three protocols pulled from ClinicalTrials.gov span the difficulty range:

1. **NCT04650555 — BIO 300 Oral Powder Phase 1.** Clean Phase 1 dose escalation in healthy volunteers. Uses the NIH/FDA Phase 1 template format. Numbered Schedule of Activities, clear synopsis, modest amendment surface. The "parser must handle this perfectly" baseline. URL: `https://cdn.clinicaltrials.gov/large-docs/55/NCT04650555/Prot_SAP_000.pdf`

2. **NCT04965181 — iQuit Mindfully behavioral RCT.** Multi-arm RCT (~485 participants), behavioral research vocabulary, COVID-era modifications buried in amendment history, biospecimen sub-component (saliva cotinine), virtual-vs-in-person procedural changes. Stress-tests consistency checks because behavioral language drifts between sections. URL: `https://cdn.clinicaltrials.gov/large-docs/81/NCT04965181/Prot_SAP_000.pdf`

3. **NCT02561156 — TAK-653 Phase 1 with Amendment 06.** Long protocol, full amendment history table, redacted CCI sections (parser must handle redaction artifacts), complex Schedule of Assessments spanning multiple study parts (SRD/MRD), embedded toxicology tables. The "if the parser handles this it handles most things" stress test. URL: `https://cdn.clinicaltrials.gov/large-docs/56/NCT02561156/Prot_000.pdf`

Two HRP-503 templates from UC Davis cover institution-authored protocol structure (different from sponsor-authored):

4. **HRP-503 General.** `https://irb.ucdavis.edu/wp-content/uploads/HRP-503-TEMPLATE-PROTOCOL-General.docx`
5. **HRP-503 Records/Data/Specimen.** Secondary data variant. `https://irb.ucdavis.edu/wp-content/uploads/HRP-503-TEMPLATE-PROTOCOL-Record-Data-Specimen-Review.docx`

### 9.2 Application Fixtures

Two reference structures from SJSU (uses IRB Mentor smart form, publishes PDF previews):

1. **SJSU populated sample.** Fictional but fully populated IRB application demonstrating expected level of detail. Use as the "all required fields filled" baseline for the completeness check. URL: `https://www.sjsu.edu/research/docs/irb-mentor-sample-application.pdf`
2. **SJSU blank application.** Same form unpopulated. Use as the "all required fields empty" test. URL: `https://www.sjsu.edu/research/docs/irb-mentor-blank-application.pdf`

These are *reference structures*, not the actual schema. The institutional partner's form is the real schema. The SJSU files are sufficient for prototyping the extraction pipeline and writing the first completeness/consistency tests, but phase 4 cannot complete until the partner's form is in hand.

### 9.3 Paired Submissions (Built with SME, Phase 5 Onwards)

Real value emerges when protocol and application are paired with known findings. The SME constructs these by:

1. Taking a populated baseline (SJSU sample, or institutional submission once available)
2. Pairing it with a real protocol (one of the ClinicalTrials.gov fixtures)
3. Deliberately introducing failure modes: empty out 4-6 required application fields (completeness test), or alter sample size / age range / consent process to contradict the protocol (consistency test)
4. Recording ground truth findings in `ground_truth.yaml` for automated assertion

Target for phase 5: 5-10 paired submissions covering completeness failures, consistency failures, exempt vs expedited vs convened triage, and at least one with a Subpart B/C/D applicability trigger.

### 9.4 How Fixtures Are Committed

Binary files are gitignored. The repository tracks:
- A `README.md` per fixture directory listing source URLs, dates, and intended role of each file
- A `CHECKSUMS.txt` (SHA-256) so the team can verify reproducibility
- Ground-truth YAML files for paired submissions

A `make fixtures` target downloads everything fresh and verifies checksums.

## 10. Open Questions and Dependencies

These block design completion:

1. **Institutional partner's IRB application form.** Schema of the partner's form determines the completeness and consistency check structure. SJSU sample is a reference structure only. Without the partner's actual form, extraction schema for the application is provisional.
2. **eIRB system export format.** If the partner uses Click, IRBNet, Cayuse, IRB Mentor, or RAMP, confirm what export format the system can produce (PDF preview, printable view, structured export). This determines what the parser ingests for the application input.
3. **Synchronous or asynchronous workflow.** Does the analyst process a submission in one sitting or come back later? Determines whether long-running job infrastructure is needed on day one.
4. **PHI policy confirmation.** Is the de-identification approach acceptable to the institution's privacy office, or do they require a BAA path regardless?
5. **Hosting environment.** Cloud, on-prem, hybrid. Affects auth, storage, and LLM provider choice.
6. **OHRP guidance documents in scope.** SME selection of which guidance documents become part of the pinned corpus.

Items 1 and 2 block phase 4. Items 3, 4, 5 block phase 10. Item 6 blocks phase 2.

## 11. Phased Development Plan

### Status (2026-04-30)

Original Phases 1–3 are **complete and shipped** (parse + de-identify +
regulatory corpus + check-mapping validator + LLM gateway + audit log).
Phases 4–10 from v0.1 of this document are **superseded** by the rebuild
phases R1–R8 below, which restructure the system around the 6-stage
workflow.

The original phase descriptions remain in v0.1 (git history) for
context. The text below is the active plan.

### Rebuild Phase R1 — Doc + scaffold realignment + MCP wiring (~3 days)

- Rewrite this design.md (you are reading the result).
- Update CLAUDE.md and README.md.
- Scaffold `frontend/` with Vite + React + TS + Tailwind + shadcn/ui.
- Create empty modules: `src/api/`, `src/jurisdictional/`, `src/triage/`,
  `src/review/`, `src/determination/`, `src/postapproval/`,
  `src/letters/`, `src/mcp/`. Move `src/web/pipeline.py` →
  `src/pipeline.py`.
- Decommission Jinja templates and HTML routes.
- Wire eCFR MCP (refresh-only) — see §14.
- Replace `scripts/fetch_corpus.py` with `scripts/refresh_corpus.py`.
- Alembic 0005 migration: `submission_stages` table; backfill existing
  submissions.

### Rebuild Phase R2 — JSON API for existing capabilities (~3 days)

- `src/api/submissions.py`: POST/GET endpoints for upload + status.
- Frontend `DashboardPage` + `IntakePanel` re-create current capability.
- Existing 26 pytest tests stay green; add `tests/api/` for shape tests.

### Rebuild Phase R3 — Stage 2: Jurisdictional Determinations (~4 days)

- New entries in `corpus/check_to_section.yaml`: `is_research`,
  `human_subjects`, `institution_engaged`.
- `src/jurisdictional/gates.py` + versioned prompts.
- Letter templates (`not_research.md`, `nhsr.md`, `not_engaged.md`).
- Alembic 0006: `jurisdictional_checks`.
- Short-circuit logic in `src/pipeline.py`.
- Frontend `JurisdictionalPanel` + `StageStepper` skipped-state rendering.
- SME checkpoint.

### Rebuild Phase R4 — Stage 3: Triage & Classification (~3 days)

- `src/triage/classifier.py` — exempt / expedited / full_board + Subpart
  flags. Uses `corpus.loader` for cited rationale.
- Frontend `TriagePanel`.
- SME checkpoint.

### Rebuild Phase R5 — Stage 4: Review (~6 days)

- `src/review/runner.py`, `exempt.py`, `expedited.py`, `full_board.py`
  (walks § 46.111(a)(1)–(7) + (b)).
- Hard validation: paired evidence + citation; strict-prompt retry on
  failure, `needs_human_review` after two failures.
- Frontend `ReviewPanel` with `SourceDocumentViewer` (PDF.js) + `FindingCard`.
- SME checkpoint.

### Rebuild Phase R6 — Stage 5: Determination + Revisions (~4 days)

- `src/determination/workflow.py` — Approved / Contingent / Deferred /
  Disapproved state machine.
- `src/determination/revisions.py` — stipulation tracking, PI revision
  intake.
- `src/letters/generator.py` — templated letter generation.
- Alembic 0007 (`determinations`, `stipulations`) and 0008 (`revisions`,
  `determination_letters`).
- Frontend `DeterminationPanel` with `StipulationEditor` + `LetterPreview`.
- SME checkpoint.

### Rebuild Phase R7 — Stage 6: Post-Approval Oversight (~4 days)

- `src/postapproval/continuing_review.py`, `amendments.py`,
  `adverse_events.py`.
- `submissions.parent_submission_id` + `approved_against_corpus_version`.
- Alembic 0009 (`post_approval_events`) and 0010 (extension columns).
- Frontend `PostApprovalPanel` timeline.
- SME checkpoint.

### Rebuild Phase R8 — Hardening + Auth + Deploy (~4 days)

- SQLite → Postgres, local fs → S3, BackgroundTasks → Arq.
- Session auth (FastAPI Users) replaces dev `X-Analyst-User` header.
- Audit log surface in the UI.
- Deployment to chosen environment.

**Total:** ~30 engineering days. Calendar: 6–9 weeks given SME review at
each stage checkpoint.

---

### Phase 1: Walking Skeleton (Day 1 to Day 2) *(superseded — v0.1 archive)*

Goal: end-to-end shape exists, real PDF parsing works, you can demo something.

Deliverables:
- Repo initialized with Nix flake, pyproject.toml, src layout.
- FastAPI app with one POST `/submissions` upload endpoint and a GET `/submissions/{id}` status page.
- SQLite database with `submissions` and `documents` tables.
- Docling integration that parses an uploaded PDF on background task and writes structured JSON to disk.
- Jinja page rendering parsed sections from a submission.
- Three protocol fixtures pulled from ClinicalTrials.gov per section 9.1 (NCT04650555, NCT04965181, NCT02561156). Binary files gitignored. `tests/fixtures/protocols/README.md` and `CHECKSUMS.txt` committed. `make fixtures` target downloads and verifies.
- pytest harness with one passing test that parses NCT04650555 (the cleanest fixture) and asserts section count > 0 and Schedule of Activities table is present.

Out of phase 1: PHI handling, LLM calls, regulatory corpus, checks, findings, auth, application parsing.

Acceptance: `make fixtures && make test` passes. Upload NCT04650555_BIO300.pdf via the web UI and see the parsed sections render in the browser.

### Phase 2: Regulatory Corpus and Mapping (Day 3 to Day 5) *(superseded)*

Deliverables:
- 45 CFR 46 parsed into section-keyed markdown with frontmatter.
- Loader function that returns the text of a section by ID.
- Skeleton `check_to_section.yaml` covering 46.111(a)(1) through (a)(7), populated with the SME.
- Validator that confirms every cited section ID in the mapping resolves to a real corpus file.
- Tests for the loader and validator.

### Phase 3: PHI De-identification (Day 6 to Day 8) *(superseded)*

Deliverables:
- Presidio integration with custom recognizers for clinical context.
- LLM verification pass against a model with appropriate data handling.
- De-identified working copy stored alongside encrypted original.
- Tests using a synthetic PHI-loaded fixture.
- Audit log entries for every de-id operation.

### Phase 4: Field Extraction (Day 9 to Day 12) *(superseded)*

Requires: institutional partner's actual application form (open question 1).

Deliverables:
- Pydantic schema for protocol fields and application fields.
- Protocol extractor with prompt versioning.
- Application extractor with prompt versioning.
- Source excerpt and page tracking on every extracted field.
- Extraction confirmation UI (HITL gate 1).
- Tests against fixture protocols and applications with expected extraction outputs.

### Phase 5: Completeness and Consistency Checks (Day 13 to Day 16) *(superseded)*

Deliverables:
- Completeness check that compares extracted application fields against required-field schema.
- Consistency check that compares paired protocol and application fields.
- Findings written to database with evidence and (where applicable) citation.
- Workspace UI showing findings with status controls.
- 5-10 paired submissions in `tests/fixtures/paired_submissions/` built with SME, each with `ground_truth.yaml`. Tests assert generated findings against ground truth.

### Phase 6: Triage Classification (Day 17 to Day 19) *(superseded)*

Deliverables:
- Triage classifier covering exempt, expedited, convened.
- Subpart B/C/D applicability detection.
- Triage confirmation UI (HITL gate 2).
- Pathway routing into the appropriate downstream checklist.
- Tests with fixture submissions that should resolve to each pathway.

### Phase 7: 46.111 Checklist Runner (Day 20 to Day 25) *(superseded)*

Deliverables:
- Runner that walks 46.111(a)(1) through (a)(7) plus (b).
- Each check produces finding + severity + evidence + citation.
- Hard validation of citations against the corpus.
- Re-run on validation failure with stricter prompt; mark `needs_human_review` after two failures.
- Tests with fixture submissions and expected finding categories.

### Phase 8: Findings Workspace (Day 26 to Day 28) *(superseded)*

Deliverables:
- Full workspace UI with source highlighting on hover.
- State machine transitions wired up.
- Analyst notes field per finding.
- PI query queue (list of items flagged for clarification).

### Phase 9: Report Generation (Day 29 to Day 31) *(superseded)*

Deliverables:
- DOCX template with all sections.
- PDF export.
- Report generation endpoint and download flow.
- Audit summary appended to every report.

### Phase 10: Hardening (Day 32 to Day 35) *(superseded)*

Deliverables:
- Move from SQLite to Postgres.
- Move from local storage to S3-compatible object storage.
- Background job queue (Arq).
- Auth with session management.
- Audit log surface in the UI.
- Deployment to the chosen hosting environment.

## 12. CLAUDE.md Orientation (to be created in repo root)

A short companion file telling Claude Code what matters most in this codebase:

- Type hints everywhere.
- Functions under 100 lines.
- Pydantic schemas for every LLM input and output.
- Every LLM call goes through `src/irb_prereview/llm/client.py` so audit logging is consistent.
- Every regulatory citation goes through the corpus loader; never hardcode regulation text in prompts or code.
- Tests for every check; fixture binaries live in `tests/fixtures/` and are gitignored, but `README.md` and `CHECKSUMS.txt` per fixture directory are tracked.
- Prompt versions are strings in `src/irb_prereview/llm/prompts/`; bump the version when changing a prompt.
- Vocabulary: use exempt, expedited, convened, minimal risk, greater than minimal risk. Never use "no risk" or "high risk."
- "IRB application" means the institutional partner's actual application form, not HRP-503. HRP-503 is a protocol template.

## 13. What Not to Build

Listed explicitly so it does not creep in:

- Agent autonomy beyond the fixed 6-stage workflow.
- Vector RAG over the regulatory corpus. Section-keyed lookup only.
- Multi-tenant infrastructure.
- SSO at MVP (lands at R8).
- Prompt experimentation framework.
- Real-time collaboration features.
- Chat interface to the system.
- Anything involving 21 CFR 50, 56, 312, 812 until the human-subjects path is stable and shipped.
- **Autonomous letter issuance.** The system drafts; the analyst confirms; the system records. Letters never leave the system without a confirmation event in the audit log.
- **Runtime LLM access to MCP tools.** The eCFR MCP is used at corpus-refresh time only; the LLM tool surface during reviews is fixed and deterministic (§14).
- **Adversarial PI interaction.** The system communicates with PIs only through analyst-confirmed letters and the explicit revision-stipulation loop in Stage 5.

## 14. Regulatory Source: eCFR via MCP (refresh-only)

The local section-keyed corpus under `corpus/cfr_45_46/` stays canonical
and unchanged in shape — it is what every finding cites against, what the
validator gates, and what the runtime reads. The MCP integration is
narrowly scoped to **change detection and corpus refresh** — not the
runtime hot path.

**MCP server:** [`ecfr-mcp`](https://github.com/1102tools/federal-contracting-mcps/tree/main/servers/ecfr-mcp)
— public Python MCP server wrapping the eCFR API. Installable via
`uvx ecfr-mcp`. Three tools used actively:

| MCP tool | Used for | When called |
|----------|----------|-------------|
| `get_latest_date` | Pin corpus snapshots | Refresh + drift check |
| `get_cfr_structure` | Hierarchical TOC walk | Refresh only |
| `get_cfr_content` | Fetch authoritative section text | Refresh only |

Other tools (`compare_versions`, `search_cfr`, `get_version_history`,
`get_ancestry`) are wrapped in `src/mcp/ecfr.py` as opt-in helpers but
are **not wired into the runtime, the LLM tool surface, or any review
pathway.** They can land in a later increment if the SMEs identify a
clear use case.

### Two non-runtime modes

**Mode 1 — Corpus refresh** (replaces `scripts/fetch_corpus.py`):
operator runs `make refresh-corpus`. Walks Part 46 via the MCP, rewrites
per-section markdown files only where the body changed (SHA-256 compared),
bumps `corpus/VERSION`, records the new pin in
`corpus/cfr_45_46/_meta.yaml`, runs the citation validator, and writes a
short refresh report to `corpus/REFRESH_LOG.md` for SME review.

**Mode 2 — Change detection** (`make verify-corpus-current` in CI
nightly): calls only `get_latest_date`, compares to the local pin,
reports drift. **Drift alone is informational, not a refresh trigger.**

### Behavior when nothing has changed

The system runs against the existing pinned corpus. No MCP call happens
during request handling. No analyst action triggers MCP. No background
loop polls the eCFR. A submission opened today behaves identically to a
submission opened six months ago, assuming no manual refresh occurred in
between.

### Hard-constraint preservation

- Citations live in findings; findings cite the pinned local corpus. The
  MCP is a refresh tool, not a citation source.
- The Anthropic Messages API is not given access to MCP tools. This keeps
  the LLM-call path deterministic and the audit log readable.
- `python -m corpus.check_mapping validate` always runs against the local
  pinned files. MCP can't be called to "rescue" a missing citation.

---

# v0.4 subsystems

The following sections describe the operational subsystems that landed in
v0.4 (post-v0.3 bundle). None of them changes Stage 2–6 product logic;
they sit alongside the 6-stage spine. SME validation questions for each
were settled in the 2026-08-15 SME answer packet, §8.

## 15. Adaptive Institution Branding

### 15.1 Goal

Given an institution's public website URL, derive a complete UI theme —
colors, typography, logo, radius, light/dark intent — and apply it to
the entire IRB Explorer chrome. Validated WCAG-AA. Reversible.

The institution is a single tenant per deployment (multi-tenant is out
of scope; see §3.2). The brand kit is therefore a singleton at runtime,
backed by an append-only version table for rollback.

### 15.2 Pipeline (`src/branding/pipeline.py`)

```
URL ──► Playwright headless render (Chromium)
     ──► DOM/CSS/manifest scraper       (src/branding/scraper.py)
           - <meta name="theme-color">
           - <link rel="icon"> + apple-touch-icon
           - <link rel="stylesheet" href="...fonts.googleapis.com...">
           - <style> CSS hex colors
           - OG image + site name
     ──► Screenshot palette sampler     (src/branding/palette.py)
           - PNG → k-means in RGB → top-k dominant colors
     ──► Claude vision via gateway      (src/llm/client.py:call_vision)
           - prompt: src/llm/prompts/brand_extract.py
           - input: scraped candidates + screenshot
           - output: BrandKitCandidates (Pydantic v2)
           - fallback: if vision call fails, build candidates from
                       scraped + palette and continue
     ──► WCAG-AA contrast check         (src/branding/contrast.py)
           - 7 token-pair checks (primary on surface, white on primary,
             accent on surface, text on surface, text-muted on surface,
             text on surface_alt, secondary on surface)
           - text needs ≥4.5:1, UI needs ≥3:1
           - failing tokens get hue-preserving substitute suggestions
     ──► brand_kit_versions row written, confirmed_at = null
```

### 15.3 Wizard UX (`/admin/brand`)

Four steps:

1. **URL** — institution's main website + optional brand-guidelines URL.
2. **Extracting** — progress stream showing each pipeline step. Each
   step also writes an `audit_events` row (`brand.extract_started`,
   `brand.extract_completed`, or `brand.extract_vision_failed`).
3. **Confirm tokens** — analyst picks among candidate hexes per token,
   sees real-time contrast feedback (client-side luminance math at
   `frontend/src/lib/contrast.ts`). Failing tokens block the Continue
   button. Custom hex input is also contrast-checked. Each per-token
   decision writes a `brand.token_chosen` audit row.
4. **Live preview + confirm** — the real chrome (not a mockup) is
   rendered with the draft kit via CSS variables injected into
   `:root`. Confirm calls `POST /api/admin/brand/version/{id}/confirm`,
   which re-runs WCAG-AA server-side (defense in depth) and flips the
   active pointer. The frontend invalidates `["brand", "active"]` and
   the `ThemeProvider` re-fetches without a reload.

### 15.4 Data model

```
institution_brand                 -- singleton (id = 1)
  id, active_version_id, created_at, updated_at, active_version (rel)

brand_kit_versions                -- immutable, append-only
  id, source_url, source_guidelines_url, extracted_at, extracted_by,
  raw_kit (JSON BrandKitCandidates), applied_kit (JSON BrandKit),
  contrast_report (JSON), llm_call_id (FK), confirmed_at, confirmed_by,
  assets (rel)

brand_assets                      -- content-addressed
  id, version_id, kind ∈ {"logo","favicon","font_woff2"},
  sha256, mime_type, byte_size, metadata (JSON)
```

Logos and font files live at `{STORAGE_DIR}/brand/{sha256}.{ext}` —
same pattern as LLM blobs.

### 15.5 Theme delivery (`frontend/src/components/ThemeProvider.tsx`)

Tailwind tokens reference CSS variables (e.g., `bg-primary` resolves to
`background-color: hsl(var(--primary))`). The `:root` defaults in
`frontend/src/index.css` keep the app rendering when no brand kit is
configured. `ThemeProvider` fetches `/api/brand/active` on boot, injects
an `<style id="brand-vars">` block with the kit's CSS variables, and
loads Google Fonts dynamically. Step 4 of the wizard uses the same
injection with a `useEffect` cleanup so abandoning the wizard restores
the prior chrome.

### 15.6 Hard constraints (v0.4 additions)

- **Brand kits are drafts until confirmed.** Confirm re-runs WCAG-AA;
  failing kits return 422.
- **Branding vision call audit-logs identically to text calls.** Image
  bytes are base64-encoded into the serialized hashing payload so the
  SHA-256 input hash includes them. Sending a screenshot of the
  institution's public homepage to an external vision service was ratified
  2026-08-15 (ask 8.2 Q1: "Yes"), as was the analyst colour-confirmation gate
  (Q3: "Yes"). Which vendor account it runs under is routed to Privacy and
  unanswered (Q2: "No idea").
- **AA failures are refused by default; an override exists and is audited.**
  Strict refusal was chosen during brainstorming and shipped with no escape
  hatch at all. SME ask 8.2 Q4 (2026-08-15) asked whether that was right or
  whether an institution whose brand colour happens to fail needs a way
  through, and the answer was "Override."

  So: `POST .../confirm` still returns 422 on any failing token. Getting past
  it requires `override_contrast_failures: true` AND a non-empty
  `override_reason`, and writes a `brand.contrast_override` audit event
  carrying every failing token and its measured ratio. The override cannot be
  reached by retrying, and a kit that used it is marked as such in the
  response.

  Note what the SME did NOT ask for and what was not built: no per-token
  override, no silent downgrade to AA-large, and no setting that disables the
  check. The default is unchanged.

### 15.7 Drift detection

`scripts/verify_brand_current.py` (invoked by `make verify-brand-current`)
re-extracts from the active kit's source URL and diffs the resulting kit
against the active one. Writes `brand.drift_detected` (or
`brand.drift_check_clean`) to `audit_events`. **Never failing** — same
posture as the eCFR drift check.

### 15.8 Open dependencies

- **OPEN-B1 is closed and its marker never existed.** `grep OPEN-B1 src/`
  returns nothing, on this branch and on `main`. Branding was judged
  install-wide and `brand_routes.admin_router` carries
  `Depends(require_system_admin())`; `BRAND_ADMIN_ENABLED` stays as a
  presence flag, checked ahead of the gate so a disabled wizard 404s rather
  than 403s, and whether to mount it is a product question rather than an
  open dependency. Listed here as closed rather than deleted, because a
  reader who met the marker name in an older doc needs to find out what
  happened to it.
- **OPEN-B2** (`src/branding/extractor.py`): brand-guidelines PDF
  parsing currently falls through to the existing PDF parsing infra; a
  dedicated SOP-style prompt would lift quality.
- **OPEN-B3** (`src/branding/extractor.py`): non-Latin / RTL
  institutional sites may need self-hosted typography this extractor
  does not yet vet.

## 16. Auth — Identity, Module Roles, Vendor Elevation

*(Rewritten 2026-09-03, branch `feat/identity-and-module-roles`. The
previous text described a global `role ∈ {user, admin}` on the user record;
that model is gone. Migration 0028 is where it went.)*

### 16.1 Goal

Every API route except `/api/healthz` requires a session; unauthenticated
requests get 401. Beyond that, three things had to become true at once:

1. An institution that buys two products should not be forced to give a
   person the same standing in both. Role is therefore held **in a module**.
2. The vendor sometimes has to get into a customer install, and that access
   must be time-limited *by the schema*, not by good intentions.
3. The access rule for a group of routes should be stated **once**, where a
   newly added route cannot miss it.

### 16.2 The model

**`Module`** — `irb_review | consent`. An identifier, not an entitlement:
whether a module is installed and switched on is a separate question, and a
role may be granted for a module that is not currently enabled and simply
does nothing until it is.

**`ModuleRole`** — `admin | analyst`. Two values, deliberately.

**`user_module_roles`** (migration 0028) — one row per person per module,
`UNIQUE (user_id, module)`. One role per person per module means re-granting
*is* how a role is changed, so there is no precedence rule between
simultaneously-held roles to get wrong. `src/auth/roles.py`'s
`grant_module_role` / `revoke_module_role` are the only writers, the same
single-writer discipline `record_event` has for `audit_events`.

**`super_admin_grants`** (migration 0028) — install-wide vendor elevation.
**Super-admin is deliberately not a `ModuleRole`.** Modelling it there would
make permanent vendor access representable, and `expires_at` is NOT NULL, so
*"forever" is unrepresentable in the schema* — a stronger guarantee than a
convention that discourages it. An unexpired, unrevoked row **is** the
privilege: `active_grant()` is queried per request and never cached into the
session, so revocation takes effect on the next request rather than at next
login.

**`users.role`** survives migration 0028 as a legacy column only. It is still
written (bootstrap, `auth.local.create_local_admin`, `POST /api/auth/setup`)
and still shown in the Users list, and **since 2026-09-04 it is read by
nothing that decides anything** — `auth/bootstrap.py` was the last reader and
stopped. `tests/auth/test_legacy_role_column.py` holds the structural half,
stated exactly: **every `.role` attribute read anywhere in `src/` is one of a
short list traced by hand**, and exactly one entry on that list touches
`users.role` at all (`api/admin/users.py` rendering it in the Users response).
No test can distinguish an access decision from any other expression — the
judgement is human, made once per listed read — so what the test enforces is
that the judgement is re-made whenever the list would change, in either
direction (a new read fails; a listed read that no longer exists fails too).
Before 2026-09-04 it claimed the same thing while matching nothing at all: it
filtered on the literal string `User.role`, which appears nowhere in `src/`,
and could not see an instance read like `user.role` even in principle.

It had to stop, because the column **drifts and cannot be trusted**:
`grant_module_role` and `revoke_module_role` never mirror into it, so demote
an administrator to analyst and the row says `role='admin'` for the life of
the install. `_an_admin_already_exists` asking it could therefore only add a
false positive — a row that reads "administrator" and confers nothing — and
that false positive keeps the bootstrap promotion shut on an install with **no
working administrator**, the exact lockout bootstrap exists to prevent.
Until 2026-09-04 that combined with there being no per-user delete anywhere in
the product to mean **a person could be demoted but never removed**, their
stale `role='admin'` outliving the access it once described. Migration 0031
(§16.11) removed the schema-level half of that: a user row can now be deleted
without destroying the record of what they did. The stale column is unchanged
and still confers nothing.

`users` otherwise keeps `subject_id` (the IdP's stable `sub`), `email`,
`display_name`, `institution`, `created_at`, `last_login_at`.

**Migration behaviour.** Every existing user carries across into
`user_module_roles`: `user` → `irb_review:analyst`, everything else →
`irb_review:admin`. Any role that is not exactly `user` maps upward on
purpose — a data migration that demotes someone mid-upgrade silently removes
access they had yesterday, and the failure mode of mapping upward is
recoverable while the failure mode of locking an institution out of its own
install is not. Verified against a populated database before merge, not only
against a fresh one.

### 16.2a The system administrator tier (migration 0029)

**`is_install_admin` meant "admin of ANY module".** Three reviews found three
privilege escalations with that one cause — a Consent-only admin could export
IRB Review's entire audit trail, map a directory group to `irb_review:admin`,
or repoint the install's `oidc_issuer` and sign in as the IRB admin. Each was
patched where it surfaced; patching instances did not stop instances arriving,
because the gate's *name* said install and its *meaning* said module.

The product owner named the missing concept (2026-09-04):

> "Internally there are admins who run the ENTIRE module and ADMINS who run
> the ENTIRE system. They should be different and a waterfall. The overall
> admins have ALL the privileges while the subadmins do not. One person can be
> [admin of] more than one module WITHOUT being an overall admin."

**`system_admins`** (migration 0029) — install-scoped, one row per person, the
row **is** the tier. Not a `ModuleRole` value, for the same reason super-admin
is not one: it is not scoped to a module. Not a boolean on `users`, because a
boolean drifts from what it describes and row presence cannot. Modelled on
`super_admin_grants` minus the expiry and minus `revoked_at`: a vendor grant's
history is the point, while this is a standing privilege whose revocation is a
delete plus `auth.system_admin_revoked`.

**The tier is granted, never derived.** Holding `irb_review:admin` AND
`consent:admin` is still not a system admin — that sentence is the defining
property, and it is asserted at three layers:
`tests/auth/test_module_roles.py` (the type), `test_system_admin_grants.py`
(the table), `test_system_admin_scope.py` (every install-wide endpoint).

**The waterfall lives on `AuthUser`, not in the gate factories.**
`has_module` and `is_module_admin` both return True for a system admin, so
`require_module_member` and `require_module_admin` pass — and so do
`api/admin/users.py::_must_administer` and
`api/admin/settings.py::_authorize_group_map_change`, which ask the same two
questions inside route bodies. A waterfall written into the two factories
would have left those two answering "no" to the install's own administrator.

**404-vs-403 under the waterfall.** The 404 rule (§16.4) protects a fact about
what an institution bought from people who should not learn it. A system
admin is not one of those people and there is no module they cannot
administer, so they never see it; a 404 there would be the install lying to
its own administrator. The system-admin gate itself answers **403**, not 404:
`/api/admin` is this install's configuration surface, its existence is not a
fact about what was bought, and an unexplained 404 would leave a module admin
unable to tell whether they need help or have found a bug.

**Where the gate went, endpoint by endpoint.** `require_install_admin` was
renamed rather than redefined — 36 call sites across 15 files in `src/`, by
the count recorded in §16.2a — so every one had to be re-read instead of
silently inheriting a new meaning — and split in two:

*The counting method is recorded beside the number, the way §16.4 does for the
route count, because three other figures on this branch turned out to be
unreproducible. This one reproduces exactly; a 2026-09-05 audit reported it as
47/22 by counting the whole tree with a different matcher, which is why the
scope (`src/`) and the command are now written down rather than the number
alone.*

| Router | Gate | Why |
|---|---|---|
| settings, retention, signal, mlpacks, environment, vendor, mock-IdP directory, `system-admins` | `require_system_admin` | install-wide; each is authority over every module's records in disguise |
| users | `require_any_module_admin` | a module admin must be able to staff their own module; `_must_administer` decides per module inside |
| kb, learning, documents, audit | `require_module_admin(IRB_REVIEW)` | IRB Review's own content (unchanged) |
| `/admin/brand` wizard | `require_system_admin` | institution-wide branding |

`require_any_module_admin` is `is_install_admin`'s old predicate under a name
that says what it asks. It is right for exactly one router.

**Granting.** First run creates system admin #1 — all three first-run paths
(`POST /api/auth/setup`, `auth.local.create_local_admin`, the
`BOOTSTRAP_ADMIN_EMAIL` promotion) grant it alongside `irb_review:admin`.
After that, only an existing system admin may grant it: `PUT`/`DELETE
/api/admin/system-admins/{user_id}`, on a router gated by the tier itself.

**The last-system-admin guard** mirrors §16.5's, including the lock ordering
(refuse on an unlocked count — fail-closed; allow only after locking and
re-counting). It applies to a caller removing themselves, which is the case it
is for. There is deliberately no self-service recovery: if every row is lost
outside the product, the ways back are the vendor tier and direct database
access. `BOOTSTRAP_ADMIN_EMAIL` was NOT widened to cover it — doing so would
make control of one email address control of any install that has a module
admin, a larger hole than the one it would close.

**`_authorize_identity_change` collapsed into this.** Added 2026-09-04, it
asked for "admin of every module `installed_modules()` reports" — a stand-in
for a tier that did not exist, and wrong in both directions: on the
single-module install every institution actually runs it was satisfied by the
module's own admin, and its answer moved whenever a module gained or lost its
last grant (an install-wide permission that changed because somebody was
hired). It is now a system-admin check and `installed_modules()` is deleted.

**Migration behaviour.** The backfill reads `users.role`: every user whose
pre-branch role is `admin` becomes a system administrator, and nobody else.
That is the column that decided install-wide authority before this branch
existed, and the only statement about it the branch did not write itself. An
install with no `admin` row gets no system administrator, and
`BOOTSTRAP_ADMIN_EMAIL` is the way in — an install that had no administrator
had none to preserve.

*This read `user_module_roles` until 2026-09-05, taking everyone who
administered every module with grants, and justified itself by saying those
people "already satisfied 'admin of any module' the moment before". The
reasoning was circular: those rows did not exist one revision earlier —
migration **0028** wrote them, mapping every `users.role != 'user'` (the
retired `reviewer` included) to `irb_review:admin`. On a single-module
install, which is every install today, "admin of every module present" is
therefore every row 0028 had just written, and every former content reviewer
— the role that granted knowledge-base authority explicitly WITHOUT admin —
woke up holding settings, `oidc_issuer`, vendor access and the install-scoped
audit trail. The multi-module caveat that was supposed to bound the fallback
never bound anything, because a single-module install has exactly one module.
Each migration was defensible read alone; the escalation was in the
composition, which is why the test that holds it
(`tests/auth/test_upgrade_from_a_populated_install.py`) runs 0028 → 0032
against a seeded install rather than testing either one.*

### 16.3 The `reviewer` role was retired — a reversal, and its consequence

**SME ask 4.3 Q2 (2026-08-15)** asked whether the software should grow a
subject-matter reviewer distinct from a system administrator, and answered
**"Yes"**: at an IRB, the person who administers the software is not the
person who decides what it is taught. **The product owner reversed that on
2026-09-03**, after the constraint was put to them.

The consequence is stated here rather than left to be discovered: **an
institution admin now controls what the model is taught.** The knowledge
base, the learning loop, the example sets and removed documents are all
gated by `require_module_admin(Module.IRB_REVIEW)`, and no role now
separates administering the software from deciding what it learns. What
softens it is that role became *module-scoped* in the same change: "the IRB
director or designee" is an IRB Review admin and does not thereby administer
Consent or the install. That is a narrowing, not a replacement for the
distinction the SME asked for.

If ownership of that question belongs back with the SMEs, it returns as **a
decision to revisit, not as a bug**.
`tests/auth/test_reviewer_role_retired.py` is where the reversal is
recorded, and it exists because a deleted test with no successor is how a
decision quietly becomes an accident: six months on, nothing would
distinguish "we removed this deliberately" from "we broke this and no test
noticed".

### 16.4 Gating: on the router, not the route

**Five** dependency **factories** in `src/auth/dependency.py`, all called with
parentheses. `CLAUDE.md`'s table is the same five and is the operational
quick-ref; this one adds the status codes:

| Gate | Means | 404 / 403 | Mounted on |
|---|---|---|---|
| `require_module_member(Module)` | any role in that module, or the system tier | 404 if none | Consent's own router (`src/modules/consent/api.py`) |
| `require_module_admin(Module)` | admin of that module, or the system tier | 404 if not in the module, 403 if analyst | IRB Review's own content: KB, learning, removed documents |
| `require_any_module_admin()` | admin of *any* module | 403 | the Users screen, the audit trail, reading the module catalog |
| `require_system_admin()` | a `system_admins` row | 403 (never 404 — see below) | install-wide: settings, retention, signal, components, environment, vendor, the mock-IdP directory, `system-admins`, the brand wizard, every write on the Modules surface |
| `require_super_admin()` | a live vendor grant | 403 | **nothing yet** |

**This table said "four factories" and listed `require_install_admin()` until
2026-09-05.** There is no such function: it was split on 2026-09-04 into
`require_system_admin()` and `require_any_module_admin()` precisely because
"admin of ANY module" had been read as install-wide authority three separate
times, each read producing a privilege escalation. A document still describing
the conflated gate is worse than one carrying a stale number, because the
conflation is the bug. `src/web/brand_routes.py` takes
`Depends(require_system_admin())`, not the old gate.

**One of the five gates no route**, and it is `require_super_admin`.
`require_module_member` was in that sentence too and is not: Consent's router
declares it. The vendor tier is written, exported and unit-tested
(`tests/auth/test_router_scoping.py`) and no router declares it, which has a
consequence worth stating, because it is not obvious from the events table
below:

> **A vendor elevation currently produces two audit events and no evidence of
> use.** `auth.superadmin_granted` and `auth.superadmin_revoked` are written
> by `api/admin/vendor.py`; `auth.superadmin_used` is written by the gate, and
> the gate is on no route, so it cannot fire outside a test. The event a
> security reviewer actually asks about — *was this access exercised, and on
> what* — has no producer in the running system. Vendor access is real (the
> grant row exists, `AuthUser.is_super_admin` reflects it), it simply does not
> yet unlock anything that would record its use. Whatever surface it is
> eventually given must mount `require_super_admin()` rather than checking
> `is_super_admin` inline, because the recording lives in the gate.
>
> Since 2026-09-05 the emptiness is pinned by
> `tests/auth/test_router_scoping.py::test_the_vendor_tier_gates_no_route_yet`,
> so mounting it is a deliberate act with a failing test attached — and the
> three docstrings that described a live grant as conferring access say
> otherwise now. `auth.roles.LastSystemAdminError` was the worst of them: it
> offered the vendor tier as one of "the two ways back in" from a lost system
> administrator, which it cannot be. Nothing consults the privilege, and
> `api/admin/vendor.py` is itself gated on `require_system_admin`, so the
> install that would need a grant is exactly the install that cannot issue
> one. Recovery from a lost system tier is direct database access, and only
> that.

**404 versus 403 divides on knowledge.** An institution that did not buy
Consent should not learn it exists from an error code, so no role in a
module is a 404. An analyst already knows their own module exists, so
hiding it from them buys nothing and only confuses — that is a 403. A system
admin (§16.2a) sees neither: the waterfall means there is no module they
cannot administer, and the install-wide gate answers 403 because `/api/admin`
is not a secret from somebody who has an account here.

**20** per-route `Depends(require_admin)` parameters were deleted from
`src/api/admin/` for this, replaced by **three** router-level declarations
that now cover **74** route decorators between them (two declarations and 64
routes until the system-admin tier landed — see §16.2a; `api/admin/
modules.py`, the surface that switches a module on, added four, and its
install/uninstall/catalog-refresh work added three more on 2026-09-05).

*How that 74 is counted*, because it has been wrong four times — the
near-miss is 72, and the reason is below:

```
grep -hcE '^@[A-Za-z_0-9]*router\.(get|post|put|patch|delete)\(' \
  src/api/admin/*.py | awk '{s+=$1} END {print s}'
```

The character class is the whole trick. Two routers here are not named plain
`router`: `kb.py` declares its second as `_context_router`, and `modules.py`
declares `catalog_router` for the one read any administrator may make. A
pattern written `@router\.` — which looks obviously right — misses exactly
those two routes and yields 72.
`tests/auth/test_route_count.py` runs this count and fails if it and this
number disagree, so a fifth wrong figure is a test failure rather than a
document nobody re-derives.
`src/web/brand_routes.py` made the same move separately: 6 routes that took
an `_Admin = Annotated[AuthUser, Depends(require_admin)]` alias now inherit
one router-level `require_system_admin()`.

A note on that first number, because counting it wrong is easy and the wrong
answers are all plausible. 42 removed lines in `src/` *mention*
`require_admin`; 24 contain the literal `Depends(require_admin)`; **20** are
actual route parameters. The other four are two prose lines, the old
router-level `dependencies=[Depends(require_admin)]`, and the `_Admin` alias
— and the alias's own six call sites contain neither string. Prefer the
figure that answers the question asked.

The rule lives on the router
(`src/api/admin/__init__.py`), so a route added
to one of those files inherits its file's rule without anybody remembering
to decorate it — the difference between a rule and a habit.
`tests/auth/test_router_scoping.py` holds the line structurally.

The split between the two admin routers is **install-wide vs
module-owned**, not admin-vs-reviewer: settings, users, retention, signal,
components, environment and vendor access belong to no module (an institution
that bought only Consent still configures its LLM provider), while the
knowledge base, learning loop, removed documents and the audit trail are IRB
Review's own content. The IRB router is a **sibling** of the install router,
not a child, because a FastAPI child router cannot remove or loosen a
dependency its parent declares.

`require_install_admin()` rather than admin-of-a-specific-module for the
install-wide surfaces, for the same reason: requiring IRB Review admin there
would lock out an institution that bought only the other product.

#### The audit trail changed sides (2026-09-04)

It was on the install-wide list, on the reasoning above. That reasoning is
about **configuration**, and the audit trail is not configuration — its
payloads carry submission ids, document filenames, PI names, finding text and
letter ids, and `/audit/export` hands the lot over in one file. Since
`is_install_admin` is `ADMIN in module_roles.values()`, the effect was that
**an admin of Consent alone could take a full, un-redacted export of IRB
Review's entire trail** without holding a single role in IRB Review — while
`_must_administer` in `api/admin/users.py` already refused that same person
the far smaller privilege of naming an IRB Review analyst. The larger
privilege was behind the weaker gate. It was never live exposure, because
Consent has no surface and nobody holds `consent:admin` in practice; it would
have become live the moment the module system landed.

Reading is the privilege, not downloading: `/audit/events` returns the same
payloads a page at a time, so gating only the export would have moved the
hole. The whole router moved to `irb_router`.

**And then it moved again the same day — `OPEN-AUDIT-SCOPE`, closed.** The
module gate was fail-closed and right, and it was still wrong in two
directions: a Consent-only install would have had a trail of Consent events
and no administrator able to read it, and install-wide events
(`settings.changed`, `auth.superadmin_granted`, `retention.purged`) belong to
no module and were visible only to an IRB Review admin — so the person who
changed the LLM provider could not read the log of having done so.

Both needed the same thing, and it was a migration rather than a gate. **0030
tags every row with its scope** (§22.9) and the reads filter on it, so the
router asks `require_any_module_admin()` again and what a caller sees is
decided by `visible_scopes`, not by the door. A module admin sees their
module's events and nothing else; install-wide rows are the system
administrator's. Pinned in both directions by
`tests/auth/test_audit_scope_visibility.py` — what a Consent-only admin does
see, and that an admin of *every* module still sees nothing install-wide.

`AdminPage.tsx` matches: Knowledge Base, Calibration and Documents stay
IRB-Review-gated; Audit moved to the ungated bucket with Users, because
hiding it would have re-created in the UI the exact complaint the server had
just stopped making.

### 16.5 The last-administrator invariant

`grant_module_role` and `revoke_module_role` refuse — changing nothing, and
auditing the refusal as `auth.module_role_lockout_refused` — if the change
would leave a module with no administrator. The API turns that into a
**409**.

It is enforced **inside those functions**, not only at the route, because a
federated login is a second door: both provisioning paths call
`auth.mapping.apply_group_map`, which calls `grant_module_role` on every
sign-in with whatever `map_groups` says the directory's claims mean. A group
reassignment in the institution's IdP is therefore a second way to demote
someone, and an invariant living only in `api/admin/users.py` would walk
straight past it — an institution could lock itself out of its own install by
editing a directory group, with nobody at a keyboard to refuse it. The
refusal is caught and logged inside `apply_group_map` and sign-in continues:
a directory edit must not fail someone's login, only fail to demote them.

**"Both provisioning paths" became true on 2026-09-04.** A user row can first
appear in two places — `api.auth._provision_from_identity` (the
`/api/auth/callback` round trip) and `auth.dependency._get_or_create_user`
(the `Authorization: Bearer` path) — and only the first applied the group map.
Under the `oidc` provider, whose clients hand a token straight to the API and
never walk the callback, a directory group change therefore had no effect at
all; the sentence above was true only for `mock`. It failed closed — a stale
map kept a role, it never granted one — but a revocation that lands only on
the door someone did not use is not a revocation. `apply_group_map` exists so
there is one answer to "what do this institution's groups mean" rather than
one per code path;
`tests/auth/test_callback_providers.py` exercises it on the bearer door,
including the last-admin refusal and the "an empty map revokes nothing" rule.

The count is taken **behind a lock** (`_lock_module_admin_rows`), mirroring
`audit.chain.lock_head` and for the same reason: two admins of one module
revoking each other simultaneously can each read the same stale "how many
other admins" answer and both succeed, leaving zero. SQLite takes the
whole-database write lock with a no-op write first; Postgres uses
`SELECT ... FOR UPDATE` on the module's admin rows.

**The lock is taken only on the path that writes (2026-09-04).** Making the
bearer door apply the group map made `_refuse_if_last_admin` a *per-request*
code path, and taking SQLite's whole-database write lock on every request one
misconfigured user makes would serialize the install behind one bad
`group_map` entry. So the "how many other admins" count is read unlocked
first, and the lock is acquired (and the count re-read behind it) only when
that first read says a demotion would be ALLOWED — the branch that then
changes a row. Refusing on a stale count is fail-closed: the worst it can do
is refuse a demotion that a moment later would have been legal, which changes
nothing and locks nobody out. Allowing on a stale count is the unsafe
direction, and allowing still happens only under the lock, so
`tests/auth/test_lockout_concurrency.py`'s two races are decided exactly as
before.

**The refusal is audited when it is news, not once per request.** Same cause.
A directory that calls a module's last administrator an analyst produces the
same refusal on every request that person makes, and each `record_event`
contends on the single `audit_chain_head` row — one wrong `group_map` entry
was unbounded audit growth. `auth.module_role_lockout_refused` is now written
once per standing misconfiguration for the `idp` source (suppressed while the
identical refusal is still the latest `auth.module_role_*` event for that
person and module) and **every time** for a source with a person behind it:
an admin who tries twice was refused twice, and how many times somebody tried
is the question this event exists to answer. `_AUTOMATIC_SOURCES` in
`src/auth/roles.py` is the whole list, and it holds one entry. Knowingly
lossy in one case: a map fixed and later broken the same way is suppressed,
because repairing it emits no event of its own.

### 16.5a `AuthSettings.group_map` is a grant, and is gated per module

`PUT /api/admin/settings/auth` is mounted on the install-wide router, and for
issuer, client id, mode and provider that is right — an institution that
bought only Consent still has to point this install at its own IdP. It is
wrong for one field. `group_map` is the table `auth.mapping.apply_group_map`
obeys, so writing it grants module roles *wholesale*: an admin of any module
could map a directory group they already belong to onto `irb_review:admin`
and, because the bearer door now applies the map, hold IRB Review admin on
their next **request** rather than their next login. That is the same class as
the audit-trail escalation §16.4 closed, arriving by a different door — and it
is strictly larger than the privilege `api/admin/users.py::_must_administer`
already refuses the same person, which is naming one IRB Review analyst.

So the *field* is gated, not the endpoint: `_authorize_group_map_change`
requires admin of every module whose access the write would change. Both
sides of each differing entry count — adding `"x" -> "irb_review:admin"`
grants and removing it revokes, and a check reading only the incoming map
would let a Consent-only admin delete IRB Review's entire mapping. An entry
identical on both sides is not a change, which is what lets the admin screen
GET the whole group and PUT it back while editing only the issuer. Targets
`map_groups` itself ignores (no colon, unknown module, unknown role) confer
nothing and are not gated; the two parsers are written to agree, and
`tests/auth/test_system_admin_scope.py` pins that they do.

Reading the group stays install-wide. Seeing which groups mean what grants
nobody anything, and an admin who cannot read the group cannot round-trip the
form.

### 16.6 `PATCH /api/admin/users/{id}/role` → 501

The endpoint wrote a column that no longer affects access, so demoting
someone looked like it worked and did nothing — the worst available
behaviour for an access control. It returns **501**: not 404, because the
endpoint is not gone; not 405, because the request is not malformed; the
operation is simply no longer implementable in those terms.

Real grant and revoke are `PUT` / `DELETE
/api/admin/users/{id}/modules/{module}`.

### 16.7 The provider seam

`src/auth/providers/` defines an `AuthProvider` protocol whose entire job is
to produce one **`ExternalIdentity`** (`subject_id`, `email`,
`display_name`, `groups`) — and nothing more. **group → role mapping lives
outside every provider**, in `src/auth/mapping.py`, because what an
institution's group names mean is the institution's decision, edited by an
admin; it is the half of federated login that is genuinely ours, and it is
written once rather than three times.

Three implementations ship:

- **`oidc`** — the institution's real IdP.
- **`local`** — the offline desktop credential (username + password hash),
  used by the standalone app and by any install that has configured nothing.
- **`mock`** — a real in-process OIDC IdP with **its own SQLite database**,
  so the login round trip under test is the same dance as production rather
  than a stub, and so a demo directory can be prepared through an API rather
  than a SQLite session. That API (`src/api/admin/mockidp.py`) is
  operator/curl only — **there is no directory screen**, and its docstring
  said there was until 2026-09-04. Not building one is deliberate: the tab
  would appear only under `MOCK_IDP_ENABLED` and would cost a permanent
  conditional in an admin panel already trimmed once for tab count.

**SAML is a reserved slot, deliberately unwritten.** Attribute names, NameID
format, signing and encryption choices and metadata exchange are all
per-IdP; building it blind produces code that looks finished and fails on
first contact with a counterparty. What makes SAML cheap later is this seam,
not a speculative implementation written against nobody.

**The mock is fail-closed twice.** It is the *default* value of
`AuthSettings.provider`, so an install that configured nothing would
otherwise resolve to a demo IdP that mints its own users. It therefore
*additionally* requires `MOCK_IDP_ENABLED` — an explicit env opt-in, the
same shape as `BRAND_ADMIN_ENABLED` — and without it the fallback is
`local`. Its directory API is gated a second time inside
`api/admin/mockidp.py` (404 whenever the active provider is not the mock),
because the router is mounted unconditionally like every other one.

### 16.8 Sessions

JWT-backed, signed with `SETTINGS_ENCRYPTION_KEY`. 12 h lifetime by
default. Sign-out clears the cookie; **does not** revoke at the IdP.
Module roles are resolved into the request-scoped `AuthUser`; the vendor
grant deliberately is not — see §16.2. Future R8 work: opaque session tokens
with server-side revocation.

**Renewal: a sliding expiry on an authenticated request (2026-09-04).**
Whichever provider someone signed in through, the result is a `user_sessions`
row — a real server-side table with `expires_at` and `revoked_at` — so
extending a session is a row update, and `POST /api/auth/session/renew` is
that update. Three properties, each of which the thing it replaces lacked:

- **Authenticated.** `get_current_user` runs first. It also requires the
  `irb_session` cookie specifically: a bearer client holds no session row, and
  its token's lifetime is its IdP's to manage.
- **Extends, never resurrects.** `auth.local.live_session` — one definition of
  "live", shared with the request-time lookup — re-checks `revoked_at` and
  `expires_at`. An expired or revoked session answers 401 and stays dead.
- **Thresholded.** `SESSION_RENEW_WITHIN` is 7 of the 30 `SESSION_TTL` days,
  so a continuously-used session is rewritten (and audited,
  `auth.session_renewed`) at most once every 23 days rather than once per
  call. Below the threshold the endpoint answers 200 with `renewed: false`.

What this replaced: `/api/auth/callback` under `local` accepted the caller's
existing `irb_session` cookie and minted a fresh 30-day one from it. That
route is unauthenticated and provider-agnostic, so it was unlimited session
renewal without re-authentication, from an expired token as readily as a live
one. It stays **501** under `local` — it is the OIDC redirect handler and
`local` has no OIDC dance to finish. The capability was wanted; that was never
the way to provide it. `tests/auth/test_session_renewal.py`.

### 16.9 Audit log integration

`audit_events.user_id_fk` (nullable, migration 0010) joins to `users`.
Pre-auth audit rows keep the legacy string `user_id` field for
grep-friendly continuity. Every event written under an authenticated
session populates both columns.

Identity events are namespaced under `auth.`. **All eleven of them**, so
this table can be used as the list rather than as a sample of the
interesting ones:

| Event | Written by |
|---|---|
| `auth.user_created` | `src/auth/dependency.py` and `src/api/auth.py` — the two upsert paths |
| `auth.bootstrap_admin_granted` | `src/auth/bootstrap.py` |
| `auth.local_admin_created` | `src/auth/local.py` |
| `auth.setup_admin_created` | `src/api/auth.py` (first-run desktop setup) |
| `auth.superadmin_granted` / `auth.superadmin_revoked` | `src/api/admin/vendor.py` |
| `auth.superadmin_used` | `require_super_admin()` in `src/auth/dependency.py` — **a gate no router declares yet, so this event cannot fire in the running system; see §16.4** |
| `auth.module_role_granted` / `_changed` / `_revoked` / `_lockout_refused` | `src/auth/roles.py`, exclusively |

The first four predate this branch and are account-lifecycle events; the
`superadmin_*` and `module_role_*` rows are what it added. Only the
`module_role_*` family has a single writer — `auth.user_created` is emitted
from both places a user row can first appear, which is worth knowing before
grepping for one of them and concluding the other path is unaudited.

`_granted` vs `_changed` divides on whether a role already existed.
Re-granting a role someone already holds writes **nothing** and does not
touch `granted_by` / `granted_at` — otherwise every federated login would
rewrite the row and bury the real change (who granted admin, and when) under
a stream of identical events. Payload `source` carries provenance: `"idp"`
means the claims decided it and no person did, which is why `granted_by` is
null in that case rather than misleadingly blank. `auth.module_role_revoked`
carries `revoked_by` in both `user_id_fk` and the payload, because the row
that used to be the only record of a grant's actor (`granted_by`) is deleted
by the very operation being logged.

**There is deliberately no `auth.superadmin_expired`.** Expiry is a clock
fact, not an act anyone performs, and a background job existing only to log
it would be the wrong shape. `_used` says when vendor access was exercised;
`expires_at` says when it lapsed. **This is a deviation from the identity
spec §6, which lists four event types — the spec is what is wrong, not the
code.**

Payload keys naming people (`granted_to`, `target_user_id`, `revoked_by`)
are classified as PII in `src/audit/redact.py` and are redacted in a
redacted export.

### 16.10 Open dependencies

*(Settled and kept here for provenance: the admin-provisioning model — SME
ask 8.4, 2026-08-15 — is that the IRB Director and an IT security officer
both hold admin, with no finer roles. That answer survives the move to
module-scoped roles; it now reads as "both hold `irb_review:admin`".)*

- Which institutional IdP, with which discovery URL?
- Session lifetime + revocation policy. *(Partly settled 2026-09-04: 30-day
  `SESSION_TTL`, sliding at 7 days remaining, revocation server-side on
  `user_sessions` — §16.8. What is still open is whether the institution wants
  those numbers.)*
- **`BOOTSTRAP_ADMIN_EMAIL` after install: unset it, or keep it as recovery?**
  An operator decision with two defensible answers, and it should be made
  rather than defaulted into. While it is set, whoever controls that address
  becomes an administrator on sign-in **if the install has no working
  administrator**. The product cannot reach that state — `grant_module_role`
  and `revoke_module_role` refuse to remove a module's last admin — but a
  restored database, a hand-run DELETE or a bad migration can, and that is
  precisely when somebody needs a way back in. It is the only one left: there
  is no per-user delete (see `--reset-admin` below), `POST /api/auth/setup`
  404s forever once any user row exists, and vendor super-admin is granted by
  the institution and never self-granted (`api/admin/vendor.py`). Either unset
  it and accept that recovery means direct database access, or leave it set
  and treat the address as a credential — an account nobody else can receive
  mail at or authenticate as. `src/auth/bootstrap.py`'s docstring carries the
  same note where an engineer will meet it.
- **SAML**, when a counterparty exists to build it against (§16.7).
- **Whether the reviewer/admin distinction returns.** Reversed by the
  product owner 2026-09-03 (§16.3); it is the SMEs' question, and it goes
  back to them as a decision, not a defect.
- **`--reset-admin` — CLOSED 2026-09-04 by migration 0031 (§16.11).** It
  raised `IntegrityError` on any install that had been used, because seven
  pre-0028 tables FK'd `users.id` and none cascaded. The question that kept it
  open — what happens to a submission whose analyst is deleted — was answered
  by the product owner: neither null it nor cascade it, *snapshot* it. The
  record keeps the analyst's id and the display name it resolved to, the FK is
  gone, and `tests/desktop/test_reset_admin.py` proves the reset on a database
  seeded with real work first. What remains open is the *product surface*:
  there is still no per-user delete endpoint. The schema no longer refuses one
  — see §16.11 for what such an endpoint has to delete.

### 16.11 Attribution is a snapshot, not a join

**The rule.** A column that names WHO did something stores two values, written
together at the moment of the action: the acting `users.id` and the display
name that id resolved to *then*. `attribution.py` is the only place that
resolves one (`actor_display_name` on write, `attributed_name` on read, with
`display_name_of`'s fallback order — display name, username, email, id — used
identically by the migration's backfill SQL so a backfilled row and a
freshly-written one never disagree). It lives at the top of `src/` rather than
under `auth/` because `audit/log.py` needs it and `auth/__init__` imports
`auth.roles`, which imports `audit/log.py`.

**Why the foreign key had to go.** An FK is a standing claim that the
referenced row still exists. Every way of honouring that claim when a person
is deleted is wrong for a review record: RESTRICT refuses the delete (the
defect), CASCADE deletes the finding, SET NULL keeps the finding and erases
who made it. The snapshot is the record; a join to `users` is a convenience
that may return nothing. `tests/attribution/test_snapshots.py` holds the rule
structurally — the set of FKs to `users.id` in the ORM must be exactly the four
access ones — so a new actor column declared the old way fails rather than
reintroducing the defect quietly.

**The four that stay.** `user_sessions.user_id`,
`user_module_roles.user_id`, `system_admins.user_id`,
`super_admin_grants.user_id`. Each row IS a live access grant. Access must not
outlive the account, so those FKs are doing exactly the job an FK is for: a
delete that forgets to take somebody's access away is refused.

**What a per-user delete has to do**, whenever that endpoint is built: delete
those four sets of rows for the user, then the `users` row. Nothing else. Not
`ON DELETE CASCADE` on the schema — a cascade written for a desktop reset
would silently apply to an institutional Postgres deploy where a routine
offboarding must not take a role grant, a vendor elevation, or (worse) a
review record with it. `desktop/main.py::_reset_admin` is the one caller that
does this today, unconditionally, for every user.

**The audit trail's copy.** `audit_events.user_name` is resolved inside
`record_event` from `user_id_fk`, so no call site had to learn a new argument.
It is hashed with the row, but appended to the hashed material **only when it
has a value**: appending an empty field unconditionally would have changed the
material of every row written before migration 0031 and made a tamper-evident
table report tampering that never happened. A name that is present is
therefore covered — blank it or rewrite it and verification fails — while
history stays verifiable. It is in `redact.py`'s `_IDENTITY_COLUMNS`, so a
redacted export pseudonymises it (correlation preserved) rather than shipping
every actor's real name in a file that says it was redacted.

**Reads prefer the snapshot.** The determination letter's signature
(`letters/generator._analyst_name`), the removed-documents screen, the vendor
grant list and the elevation banner all read the `*_name` column first and
fall back to the live row only for pre-0031 rows. Display must not depend on
the `users` row existing — that is the whole point.

## 17. Admin Panel + Encrypted Settings Store

### 17.1 Goal

Runtime configuration without code redeploys. Sensitive values (OIDC
secret, S3 credentials, LLM API keys) encrypted at rest.

### 17.2 Storage

`app_settings` table (migration 0009) — one row per settings group
(auth, storage, llm, retention). Each row holds Fernet-encrypted JSON
bytes. Encryption key from `SETTINGS_ENCRYPTION_KEY` at startup; app
refuses to start without it.

Read/write through `src/settings/store.py` exclusively. No other code
touches `app_settings` directly. All changes write an `audit_events`
row with the prior value (encrypted) so a change-control trail exists.

### 17.3 Admin panel (`/admin`)

Five tabs (admin-role only):

1. **Auth** — OIDC issuer, client id, secret (sealed), mode.
2. **Storage** — local vs S3-compatible, bucket, credentials.
3. **LLM** — provider + model per call type (de-id, jurisdictional,
   branding vision).
4. **Retention** — sweep cadence + per-document-kind retention windows.
5. **Users** — list, role updates.

### 17.4 Open dependencies

- Key custody and rotation policy — routed to IT Security; unanswered.
- Whether to add finer-grained sub-roles ("auth admin", "LLM admin").

## 18. Retention Sweeper + Tombstones

### 18.1 Goal

Comply with the institution's records-retention policy without losing
the audit trail.

### 18.2 Mechanism (`src/retention/sweeper.py`)

**Purge clocks anchor on study closure, not record age** (v0.5.2; SME
answer G4, 2026-06-08: "All IRB records should follow the OHRP regs —
i.e. retention for 3 years after the study closes", 45 CFR 46.115(b)).

Scheduled (or on-demand via `POST /api/admin/retention/sweep`) job:

1. A `documents` row is purgeable iff its owning study (Document →
   Submission → Study) is `closed`, has a non-null `closed_at`, and
   that closure is older than the configured window (3-year floor).
   Documents of open or never-closed studies are **never purged**,
   regardless of how old the documents themselves are. Purge writes
   `retention_purged_at = now`, deletes the blob files from
   `{STORAGE_DIR}/`, leaves the row intact.
2. `llm_calls` rows **with** a `submission_id` are part of the IRB
   record and use the same closure anchor via the same join. Rows
   **without** a `submission_id` (branding extraction, ad-hoc admin
   calls) have no study to anchor to and keep an age-based window on
   `LLMCall.timestamp`. Purge writes `retention_purged_at`, deletes
   the `{STORAGE_DIR}/llm/{sha256}.txt` blob, leaves the row's hash
   columns intact.
3. Studies that are `closed` with `closed_at IS NULL` (legacy data
   from before the closure clock existed) are defensively excluded.
4. Writes `retention.purged` audit events; each payload records which
   anchor applied: `"anchor": "study_closed_at"` or `"anchor": "age"`.

The DB rows survive forever — `retention_purged_at` is the tombstone.
The sweep is idempotent (already-tombstoned rows are skipped).

Study closure: `POST /api/studies/{id}/close` sets `studies.closed_at`
(migration 0013; composite (status, closed_at) index) and records a
`study.closed` audit event. Double-close is refused with 409; draft
studies are closable by design (a study withdrawn before activation
still starts its retention clock).

### 18.3 Configuration

Two windows (`originals_days`, `llm_blobs_days`) in the admin panel →
Retention tab, defaulting to the 3-year OHRP floor (1095 days) per G4.
The Pydantic settings model enforces the floor (`ge=1095`): operators
can extend but not shorten below it.

### 18.4 Open dependencies (G4 sub-questions 2–5)

The closure re-anchor resolves G4's headline question; the
sub-questions remain open and ship with documented defaults:

- Per-document-kind windows (currently one `originals_days` window +
  one `llm_blobs_days` window).
- Whether tombstoning should wait out a determination/appeal window.
- PHI vs non-PHI tier — whether de-identified documents get a longer
  window than originals (currently one tier).
- Sweep cadence — nightly / weekly / manual (currently on-demand).

## 19. Multi-Provider LLM Gateway

### 19.1 Goal

Run different LLM call types against different providers, so PHI-bearing
calls can stay on a BAA-covered endpoint while non-PHI calls (e.g.,
branding extraction) can use the most capable model directly.

### 19.2 Architecture

- `src/llm/providers/base.py` — `Provider` Protocol + `ProviderName`
  Literal + `ProviderResult` dataclass.
- `src/llm/providers/anthropic_p.py` — handles `anthropic_direct`,
  `anthropic_bedrock`, `anthropic_vertex` via the official Anthropic
  SDK + `anthropic[bedrock,vertex]` extras.
- `src/llm/providers/openai_p.py` — handles `openai_direct` and
  `azure_openai` via the official OpenAI SDK.
- `src/llm/client.py:call(...)` and `call_vision(...)` accept a
  `provider: ProviderName` argument and dispatch through a
  `provider_factory`. The audit-logging path is identical across all
  variants; `llm_calls.provider` records the variant.

### 19.3 Selection model

Per-call-type defaults configurable in the admin panel → LLM tab.
Today's call types: PHI verification, jurisdictional Gates A/B/C
(when wired), brand extraction (vision). Each can map to any of the
five provider variants.

### 19.4 Open dependencies

- BAA-eligibility of each variant — routed to Privacy; unanswered
  (ask 8.3: "No idea what this is about").
- Whether to disable non-BAA-eligible variants in production.

## 20. Docker + CI/CD Posture

### 20.1 Image

Three-stage build (`Dockerfile`):

1. `frontend-builder` — `node:20-alpine`, `npm ci` + `vite build`.
2. `python-builder` — `python:3.12-slim`, installs `torch` +
   `torchvision` from the CPU-only PyTorch index FIRST, then the rest
   of `pyproject.toml`'s deps. CPU-only is deliberate: docling pulls
   torch transitively, and absent the pre-install, pip pulls the
   CUDA-flavored wheel + the entire nvidia stack (~4 GB).
3. `runtime` — `python:3.12-slim` + libpq5 + ca-certificates. Non-root
   user `app` (UID 1001). Copies the venv from python-builder and
   `frontend/dist` from frontend-builder.

Healthcheck: `python -c "urllib.request.urlopen('http://127.0.0.1:8000/api/healthz')"`
every 30 s. `CMD` runs `alembic upgrade head && uvicorn app:create_app --factory ...`.

### 20.2 CI/CD (`.github/workflows/build-image.yml`)

Triggers: push to `main`, push to tag `v*`, manual dispatch.

Steps:
1. Checkout
2. `jlumbroso/free-disk-space` — frees ~30 GB by removing
   pre-installed Haskell/.NET/Android SDK/large-packages/swap.
   Required because the ML deps don't fit in the default ~14 GB free.
3. QEMU + Buildx setup
4. Login to GHCR
5. `docker/metadata-action` — computes `:main`, `:sha-XXXXX`, `:vX.Y.Z`
   tags.
6. `docker/build-push-action` — multi-arch (linux/amd64 + linux/arm64),
   provenance + SBOM attestations on.
7. **Cosign sign** (on `v*` tag pushes only) — keyless OIDC via GHA.
   Verify one-liner is in the workflow header comment.

### 20.3 Open dependencies

- Production hosting environment (R8 final stretch).
- Arq migration for background tasks (today: FastAPI BackgroundTask
  + sync extraction).
- Postgres migration from SQLite (R8).

---

# v0.5 subsystems

## 21. Cross-Institutional Signal (content-free)

### 21.1 Goal

Accumulate a content-free record of which suggestions the system
surfaces and how analysts disposition them — locally, on the audit log
already required for the customer's own compliance need — so that
aggregate telemetry can later cross the institutional boundary under
an explicit data-rights consent. One mechanism, two purposes: the
customer's audit trail and the vendor's cross-account signal. The
strategy rationale lives in `docs/strategy/signal-and-moat.md`
(internal, not SME-facing).

Nothing here changes Stage 2–6 product logic, and no emit call is
wired into a product path yet (§21.9). The substrate ships ahead of
R3/R5/R6 because the signal is not retrofittable: every suggestion
needs a stable ID and every analyst action a content-free event from
the first deployment.

### 21.2 Suggestion IDs + catalog (`corpus/suggestion_catalog.yaml`)

Every suggestion the system can surface has a stable dotted ID:

```
{stage}.{producer}.{key}
```

e.g. `juris.gate.is_research`, `triage.classification`,
`review.check.informed_consent`, `review.required_docs`,
`determination.outcome`. Catalog v0.1.0 registers 19 IDs: 3
jurisdictional gates, triage, 13 review checks (one per
`check_to_section.yaml` key), required-docs, and determination
outcome. No `postapproval.*` IDs exist yet — they await the F1 RNI
subtype sign-off.

The catalog is an **SME-owned taxonomy YAML**, sitting alongside the
other SME-owned taxonomy files (`check_to_section.yaml`,
`document_requirements.yaml`). Each entry pins its legal
`outcome_codes`; catalog-level `reason_codes` and
`disposition_actions` lists are shared across all entries (both marked
`# OPEN: SME asks B3` pending ratification). `review.check.*` IDs must
resolve to real keys in `check_to_section.yaml`; `python -m
telemetry.check_catalog validate` exits non-zero otherwise, and the
same logic runs in the pytest suite.

### 21.3 Event family — `signal.*` rides `audit_events`

No new table. Two event types, written exclusively through
`src/telemetry/emit.py`, which validates against the catalog and then
calls the existing `audit.log.record_event` chokepoint:

- `signal.suggestion_surfaced` — payload: `suggestion_id`,
  `suggestion_version`, `outcome_code`, optional `llm_call_id` +
  `model`.
- `signal.suggestion_dispositioned` — payload: `suggestion_id`,
  `suggestion_version`, `action`, `reason_code`, optional
  `latency_to_action_ms`.

Plus `signal.consent_recorded`, written by the consent endpoint
(§21.7). An unknown `suggestion_id`, an `outcome_code` outside the
entry's list, or a `reason_code` outside the catalog list raises
`ValueError` before any DB write.

Local rows keep `submission_id` / `user_id` — that is the customer's
own audit need, and intentional. The export (§21.7) aggregates them
away. Because `audit_events` carries no `retention_purged_at` column,
the signal survives the retention sweeper's content purge (§18): the
document blobs and LLM blobs go; the content-free event rows stay.

### 21.4 The content-free invariant — enforced, not promised

Signal events carry **only** catalog IDs, enum codes, integers, and opaque
identifiers — never free text. Enforcement is structural:

- **Types.** `SuggestionSurfaced` / `SuggestionDispositioned`
  (`src/telemetry/models.py`) are frozen Pydantic models with
  `extra="forbid"` — no field can be smuggled in at call sites.
- **Pattern-constrained identifiers.** Every str field carries a
  regex + max length (dotted catalog ID, semver, UUID4, model-name
  shape). Prose does not match.
- **Structural test walker.** `annotation_contains_forbidden_str`
  recursively walks every field annotation; any `str` leaf not in the
  `ALLOWED_STR_FIELDS` allowlist registry fails CI, and prose-shaped
  field names (`note`, `rationale`, `excerpt`, …) are unconditionally
  forbidden via `PROSE_FIELD_NAMES`. Adding a str field requires a
  conscious allowlist entry with a justification comment.
- **Write-path governance.** `PUT /api/admin/settings/telemetry`
  accepts **only** `{export_enabled}` (`extra="forbid"` → 422 on anything
  else). Consent fields cannot be flipped through the generic settings
  surface — the consent-bypass hole is closed by construction.

### 21.5 Instance identity

`telemetry.instance.get_instance_id()` returns a stable opaque UUID4,
generated once and persisted in the `TelemetrySettings` group via the
settings store. No hostname, IP, or installation path is embedded —
the ID carries no meaning beyond "this installation is distinct from
that one." The vendor maps instance → customer out-of-band; the export
bundle itself carries no institutional identity.

### 21.6 Two cadences, never collapsed

- **Signal accumulates continuously, locally, in.** Every surfaced
  suggestion and disposition lands on the local audit log as it
  happens. It leaves the instance only on explicit operator action
  (§21.7).
- **Corpus/logic updates flow periodically, out.** `make
  refresh-corpus` (§14) pushes regulatory updates into the instance,
  operator-driven.

These are separate mechanisms on separate schedules. Do not build a
path that piggybacks signal upload on corpus refresh, or vice versa —
that collapses the "your data never leaves except when you pull the
bundle" guarantee.

### 21.7 Consent gate + operator-pull export

- `POST /api/admin/signal/consent` records data-rights consent — who,
  when, which clause version. The `signal.consent_recorded` audit
  event is written **before** the consent state persists, so a storage
  failure cannot produce consent-without-audit-record. Consent fields
  are settable only here (§21.4).
- `GET /api/admin/signal/export` returns the content-free bundle —
  **409** unless both `export_enabled` *and* `data_rights_consent` are
  true. Export is operator-pull only; there is no scheduled or
  automatic upload path, and none should be added.
- The bundle (`telemetry.export.build_export_bundle`) aggregates per
  `suggestion_id`: surfaced count plus outcome / action / reason-code
  histograms; envelope fields are `instance_id`, `corpus_version`,
  `catalog_version`, and month-coarse period dates. **No**
  `submission_id`, `user_id`, `llm_call_id`, free text, or
  fine-grained timestamps.
- Review-type slicing is deliberately absent: current payloads carry
  no review-type field, so the dimension is not derivable
  content-free. Future emitters may add a review-type enum dimension.
- Known future nicety (not yet implemented): a `signal.export_pulled`
  audit event recording each bundle pull.

### 21.8 Module naming

The module is `src/telemetry/`, **not** `src/signal/` — under the flat
`PYTHONPATH=src` layout a `src/signal/` package would shadow the
stdlib `signal` module. The event-type namespace strings remain
`signal.*`.

### 21.9 Future emitter call sites (contract locked now)

R3 and R5 are now wired (B1 / D1 sign-offs landed); R6 / R7 remain
gated on SME sign-offs (B2 / E1 and F1). A test-exercised reference
emitter proves the path. The call sites are:

- **R3 (Stage 2 gates).** Each gate run emits
  `signal.suggestion_surfaced` for its `juris.gate.*` ID with outcome
  `yes` / `no` / `needs_review`; the analyst's Accept / Override emits
  `signal.suggestion_dispositioned`. This **relates to, and must not
  duplicate**, the existing `stage.applicability_override` event: the
  override event records the workflow fact, the signal event records
  the content-free suggestion disposition.
- **R5 (Stage 4) — WIRED (v0.5.3).** The checklist runner emits
  surfaced per `review.check.{check_id}` (the suggestion ID derived at
  emit time from `ReviewCheck.check_id`); severity travels as outcome
  code (`fail_major` / `fail_minor`, per the SME 2-tier rubric). The
  findings workspace emits dispositioned with `action` + `reason_code`
  (`review.finding_dispositioned` records the content-free workflow
  fact alongside). The deterministic required-docs check emits
  `review.required_docs` (surfaced).
- **R6 (Stage 5).** `determination.outcome` surfaced + dispositioned
  on the analyst's outcome choice.
- **R7 (Stage 6).** RNI suggestion IDs deferred pending F1; no
  `postapproval.*` catalog entries exist yet.

### 21.10 Open dependencies

- `# OPEN: SME asks B3` — reason codes + disposition actions in the
  catalog were ratified 2026-08-15 (ask 2.4 Q4: "Yes").
- Consent-clause wording — engineering draft in
  `src/telemetry/consent_clause.py`, pending counsel review (ask 8.5 went
  unanswered).
- RNI subtype taxonomy blocks `postapproval.*`
  catalog entries.

---

# v0.6 subsystems

## 22. Audit Trail Admin Screen + Hash Chaining

The audit trail (§5.12) has been write-only since v0.1: `src/audit/log.py`
appends, and nothing in the product reads it back. This adds a 9th admin
tab that makes `audit_events` readable, filterable, chartable, and
downloadable, plus **hash chaining** (migration 0018) so the record is
tamper-*evident*. Full spec:
[`docs/superpowers/specs/2026-08-02-audit-admin-screen-design.md`](docs/superpowers/specs/2026-08-02-audit-admin-screen-design.md).

### 22.1 The constraint that shapes it

Audit payloads are **not** content-free — they carry user emails,
`subject_id`s, and document filenames, unlike the structurally content-free
signal export (§21). A download is therefore genuine data egress: the
export is admin-only, self-logging (every export writes `audit.exported`,
naming format/redaction/row_count/head_hash), and offers a redacted variant
(HMAC-pseudonymised identity, filenames dropped) for records that leave the
IRB office. Full mode is unredacted and is the compliance record.

**Which admin, since 2026-09-04: any of them, seeing only their own rows.**
This same paragraph is why `require_install_admin()` was the wrong gate — it
means admin of *any* module, and "the payloads are not content-free" is
exactly why a Consent-only admin should not have been able to export IRB
Review's. The answer was not a stricter door but a tagged row: migration 0030
scopes every event, and `require_any_module_admin()` plus a per-caller filter
gives each admin their own module's trail and the system administrator the
install's. See §22.9 and §16.4.

### 22.2 Query builder — `src/audit/query.py`

One `AuditFilter` (Pydantic) → one `build_query()`. Both the browse endpoint
(`GET /audit/events`) and the export endpoint call the *same* builder, so
"what you see is what you download" holds by construction, not by two paths
happening to agree. A test asserts the invariant directly.

Browse is cursor-paginated on **`seq`** — the chain sequence number — not on
`(timestamp DESC, id)` as originally specified. Cursor rather than offset
for the reason the spec gives (the table is append-only, so OFFSET skips
rows as new events land mid-scroll), but `seq` rather than the timestamp
pair because it is strictly better on every axis that matters here:

- **It is a total order by construction.** Every writer takes the
  `audit_chain_head` lock and takes the next `seq` (§22.5.2), so no two rows
  can share one and there is no tie to break. `(timestamp DESC, id)` needs a
  composite cursor precisely because timestamps collide — two events in the
  same microsecond are ordinary under `BackgroundTask` writers — and the
  tiebreak on a random `id` orders rows in a way no reader can predict.
- **One integer, not an encoded pair.** The cursor is a bare `seq`, which is
  what lets `GET /audit/events` validate it as `^\d{0,18}$` at the route and
  answer 422 on junk. Filter state is URL-synced (§22.6), so a stale or
  hand-edited cursor is ordinary traffic, not an internal error.
- **It is the order the chain itself is in.** Verification walks `seq`
  (§22.5.4), so browse, export, and verification all traverse the record the
  same way; a divergence report's row is the row at that position on screen.

`AuditEvent.seq` is non-NULL for every row because `record_event` is the only
writer and always chains — enforced structurally by
`test_record_event_is_the_only_writer_in_src`.

### 22.3 Export — `src/audit/export.py`

CSV (flat columns + JSON `payload` column), JSONL (lossless, one event per
line), and PDF (`reportlab`, already a dependency — no new package) all
stream over the shared query with `yield_per`, so a 50k-row export never
materializes in memory. PDF is capped at 5,000 events and says so plainly
rather than silently truncating. Every export embeds a manifest (§22.5.5)
and is bound to the chain head it names (`AuditFilter.max_seq`), so the
streamed body, the manifest's `row_count`, and the export's own
`audit.exported` event all describe exactly the same row set — even under a
write racing in mid-export.

### 22.4 Redaction — `src/audit/redact.py`

Full keeps everything. Redacted pseudonymises identity columns
(email/username/`subject_id`) via a per-instance HMAC salt (stable within
an instance, meaningless across instances — stored via `settings/store.py`,
which is why it needs `SETTINGS_ENCRYPTION_KEY`, see §22.7) and drops
document filenames outright. The manifest's own `filter` block is likewise
redacted in redacted mode via an **allowlist** (`MANIFEST_SAFE_FILTER_
FIELDS`): an analyst-typed `user` or `payload_contains` value would
otherwise leak into the header of a file whose entire premise is that it
hides identity — an unclassified new `AuditFilter` field is dropped, not
passed through, so the cost of forgetting to classify it is a missing
header line, not a leak.

### 22.5 Hash chaining — `src/audit/chain.py` + migration 0018

Each row hashes its predecessor (SHA-256 over a canonical serialization —
sorted JSON keys, fixed separators, microsecond-precision naive timestamp),
so altering or deleting any row breaks every hash after it.

#### 22.5.1 Schema

Two columns on `audit_events` (`prev_hash`, `row_hash`, both indexed
`String(64)`; genesis is 64 zeros) plus a singleton `audit_chain_head`
table (`id=1`, `head_hash`, `seq`). The head table exists to **serialize
writers** (§22.5.2), not merely to cache the tail.

#### 22.5.2 Serialization — the total order

`record_event` is genuinely called concurrently (stage runners write from
FastAPI `BackgroundTask`s, `db/session.py` sets `check_same_thread=False`),
so a chain needs a total order or two concurrent writers reading the same
tail fork it. Every write therefore locks the single `audit_chain_head` row
(`chain.py::lock_head`), reads the tail, inserts, and advances the head, all
in one transaction — **every writer contending on that one row is what
gives the chain a total order.** This is why SQLite now runs
`journal_mode=WAL` + `busy_timeout` (`db/session.py`): the lock makes
concurrent writes contend explicitly and often rather than occasionally
raising "database is locked". Postgres uses `SELECT ... FOR UPDATE` on the
head row — and that branch is **now exercised on every push**: since
2026-08-04 `.github/workflows/tests.yml` runs the whole suite twice, once on
SQLite and once against a Postgres 17 service (`TEST_DATABASE_URL`, which
`tests/conftest.py` switches the `isolated_database` fixture onto), and
`test_concurrent_writers_do_not_fork_the_chain` passes there with 20
concurrent writers and no forked chain. The old `OPEN-PG` "has never
executed" marker is superseded; see §22.8 for what remains open.

`populate_existing()` on `lock_head`'s `select()` is load-bearing, not a
style choice: sessions are built with `expire_on_commit=False`, so a
session that already loaded the head keeps an *unexpired* instance across
its own commits, and without `populate_existing()` the ORM hands that
cached instance straight back rather than reading the row the lock was
just taken on — the lock is acquired and then ignored, and the next event
chains off a stale head. That fails loudly (a `UNIQUE` violation on
`audit_events.seq`) rather than forking the chain silently, but the unique
index is a backstop, not the defence; `populate_existing()` is the defence.

`record_event` (`src/audit/log.py`) is the **only** sanctioned writer —
enforced structurally, not by convention: `AuditEvent` may not be
constructed directly anywhere else in `src/`. `src/api/studies.py` used to
build six `AuditEvent` rows by hand; unfixed, every database where a study
was created would have reported a broken chain on day one, because those
rows would carry no `seq`/`prev_hash`/`row_hash` at all. See CLAUDE.md's
Conventions §"Audit gateway".

#### 22.5.3 Verification

`verify_chain(session, *, chunk=1000) -> ChainReport` walks in `seq` order,
streamed (`yield_per`, matching `query.iter_events` — `build_manifest` calls
this before *every* export, so an unstreamed walk would materialize the
whole table ahead of a CSV/JSONL body whose entire point is that it never
does). Exposed as `GET /api/admin/audit/verify`, run on Audit-tab load.

**On failure: surface prominently, never block.** A broken chain is
evidence to investigate, not a reason to halt an IRB office, and refusing
to export would deny an investigator the record they need to investigate
the break.

#### 22.5.4 Backfill certifies migration day, and nothing earlier

Migration 0018 walks pre-existing rows in `(timestamp, id)` order and
chains them from genesis. Be honest about what that proves: a passing
`verify_chain()` certifies the state of the table **on migration day**. It
says nothing about whether a row was altered *before* migration 0018 ran —
there is no chain to have broken yet at that point. This is exactly why
chaining was pulled into this feature's scope rather than deferred: the
genesis point can never be earlier than the day the chain is added, so
retrofitting it over a year of unchained history buys materially less than
starting on day one.

The migration also carries a **frozen, private copy** of the hashing logic
(`_frozen_row_hash` etc.) rather than importing `audit/chain.py` — a
migration must reproduce the exact same backfill forever, independent of
how product code's hashing evolves; a divergence between them deserves a
deliberate data migration, not a silent reinterpretation of already-
certified history.

#### 22.5.5 Anchoring — every export is a witness, and the honest limit

**Chaining detects modification and deletion. It does not prevent
tampering.** Anyone with database write access can rewrite rows *and*
recompute the chain, and `verify_chain()` reports it clean — the chain
raises the bar, it does not make tampering impossible, and claiming
otherwise would misrepresent what this buys.

What makes an export *evidence* rather than just a dump is that it embeds a
manifest — `head_hash`, `seq`, row count, the (redaction-appropriate)
filter, export timestamp, and the verification result at export time — in
every format (a comment header in CSV, a first metadata line in JSONL, a
cover block in the PDF). An auditor who retained an earlier export holds a
**witness**: if the record is later rewritten, the old head will not match
the new one. Each export becomes an anchor point, at no infrastructure
cost — this is the property that turns "chaining detects tampering" into
something an auditor outside the database can actually use.

### 22.6 Frontend

`AdminPage.tsx` gains a 9th tab (`AuditPanel` over `AuditFilterBar`,
`AuditPulse`, `AuditTimeline`, `AuditExport` under
`frontend/src/components/audit/`). Three regions over one filter bar that
drives browse, aggregate, *and* export scope: Pulse (stat tiles,
volume-over-time, top event types), Timeline (reverse-chronological,
expandable payload JSON), Export (format × redaction, live count of exactly
what will be written). Charts are hand-rolled SVG, no new dependency — a
PyInstaller-bundled desktop app prices every dependency as bundle weight. A
chain-verification banner renders above all three regions when `GET
/audit/verify` reports `ok: false`, naming the first divergent row and
timestamp; it never blocks the screen, export included.

Filter state lives in the URL (`useSearchParams`), serialised by the same
`auditFilterParams` the API calls use, so a filtered view is bookmarkable
and pasteable and the URL cannot drift from the requests it produces.

Two properties of the screen exist because **the export controls are
navigation links** — the response is a streamed file, so a non-200 cannot
be intercepted in JS:

- Both failure modes are pre-flighted by `GET /audit/export-capability`,
  which reports per-mode availability plus `pdf_max_events`. The panel
  disables the redacted option (with the reason) when the settings key is
  missing, and disables PDF when the filter exceeds the cap, pointing at
  the uncapped CSV/JSONL instead. The 503 and the pre-flight read the same
  detection (`_redaction_unavailable_reason`), and the cap is served rather
  than hardcoded in the frontend, so the button the UI greys out and the
  error the server would raise cannot disagree.
- The packaged desktop app sets `webview.settings['ALLOW_DOWNLOADS'] =
  True` before `webview.start()` (`src/desktop/main.py`). pywebview
  defaults it off, and WKWebView then *silently cancels* any response it
  cannot display (JSONL: no file, no error) and navigates the window away
  from the SPA for anything it can (CSV, PDF) — in both cases writing no
  file while the server had already recorded `audit.exported`, making the
  trail assert an egress that never happened.

Date bounds: `<input type="date">` emits a bare date, so the **To** field
is widened to `T23:59:59.999` client-side. Unwidened, From = To returned
zero events and a month range dropped its final day while the manifest
claimed the full range. Fixed in the UI rather than the API because the
API's contract (a datetime, `timestamp <= end`) is the unambiguous side.
Timestamps are naive UTC in the database and labelled as such on both the
filter and the timeline, since the date input is a local wall clock.

### 22.7 Operational note — the settings-store dependency

Redacted export's HMAC salt lives in the Fernet-encrypted settings store
(`src/settings/store.py`), which needs `SETTINGS_ENCRYPTION_KEY`. `make
dev` does not set it, so a redacted export in the default developer setup
used to fail as a bare 500 with no client-visible explanation. The export
route now catches that specific condition
(`settings.store.SettingsEncryptionKeyMissing`, a `RuntimeError` subclass —
narrow on purpose, so an unrelated failure such as a wrong-key decryption
error still surfaces as an uncaught error rather than being reported as
"just configure the key") and returns **503** naming the missing variable
and how to generate one. Full-mode export needs no salt and is unaffected.
`GET /audit/export-capability` reports the same condition ahead of the
click via the same helper (§22.6), since a link-triggered 503 is not
catchable in the browser. See README.md's Configuration table and
`.env.example`.

### 22.9 Scope — `src/audit/scope.py` + migration 0030

One table holds three different things: IRB Review's protocol work,
install-wide configuration, and (once Consent ships) a second module's
records. `audit_events.scope` says which — a `Module` value, or the literal
`install` for rows no module owns. `String(32)`, `NOT NULL`, indexed,
`server_default='install'`.

**Not an FK and not an enum.** `install` is not a module and has no row to
point at, and the set grows with the modules; the structural test is what
keeps the values honest (each must be a real `Module` value or `install`).

**Assigned at the chokepoint, from the WHOLE event type.**
`record_event` stamps `scope_for_event_type(event_type)` and takes no `scope=`
parameter: over a hundred call sites are over a hundred chances to be wrong,
and the failure mode — a row visible to people who should not see it — is one
nobody reports. `audit/scope.py::EVENT_SCOPES` maps **112 event types across
22 distinct prefixes** (counted as `len(EVENT_SCOPES)` and the distinct first
segments of its keys); `tests/audit/test_scope.py` scans `src/` by AST and
asserts BOTH directions (an event type with no entry fails; an entry nothing
emits fails), plus that every `record_event(event_type=...)` resolves to a
literal the scan can see — **6 call sites build theirs dynamically, producing
8 event types** a grep misses.

*This paragraph said "21 prefixes" and "two of them are built dynamically"
until 2026-09-05, both figures inherited from the prefix-keyed table §22.9
replaced. Keying by prefix is what let `admin` be classified `irb_review` on
the strength of one member while `src/api/admin/` also holds settings, vendor
elevation and system-admin grants — the hole, not a simplification.*

**Unknown event types fall to `install`**, which is fail-closed: an
install-scoped row is readable by the system administrator only, so a
classification somebody forgot hides a row rather than exposing one.

**Reads filter, writes chain — and the two do not meet.** `scope` is not in
`compute_row_hash`'s material, so 0030 invalidated nothing and the migration's
backfill (which rewrites the column on every pre-existing IRB Review row)
leaves the chain verifying clean. `build_manifest` still calls
`verify_chain(session)` over the whole table whatever the filter, so a scoped
export shows only permitted rows while witnessing that the entire log is
intact. `scopes` is in `MANIFEST_SAFE_FILTER_FIELDS` — a closed vocabulary the
server sets — so a scoped export says on its face that it is scoped rather
than looking like a full one with rows missing.

**Who sees what.** `auth/dependency.py::visible_scopes` returns `None` (all
rows) for a system admin, and otherwise the modules the caller
*administers* — never `install`, for any combination. An analyst contributes
nothing (membership is not administration; reading every study's record is a
different privilege from working on one), and the vendor axis does not
waterfall in. `AuditFilter.scopes` distinguishes `None` (unrestricted) from
`[]` (nothing): `build_query` tests `is not None`, because `if filt.scopes:`
would hand the whole table to exactly the caller entitled to none of it.

**The backfill is tested directly** (`tests/audit/test_scope_backfill.py`),
because the suite migrates an empty database and the loop would otherwise
never run anywhere. On a live install it is the difference between an upgrade
and every module admin opening a blank trail.

### 22.8 Open dependencies

- `OPEN-PG` (`src/audit/chain.py`) — **closed 2026-08-04 for the branch it
  named.** `lock_head()`'s `SELECT ... FOR UPDATE` path, and the concurrency
  test that earns it, both execute against a real Postgres 17 service in CI
  on every push (`.github/workflows/tests.yml`; locally `make
  test-pg-docker`). The exercise found four real defects — see
  `docs/postgres.md`. The entry is kept, rather than deleted, so the closure
  is not re-opened from memory. **What remains open is narrower:** the
  genesis-row insert *below* that branch is still unsynchronised on
  Postgres, and two writers racing there would collide on `id=1`. Left
  un-papered-over deliberately — the condition is unreachable on any
  database migration 0018 has touched, and a silent `ON CONFLICT` upsert
  would hide a genuinely broken migration state. (Postgres as the
  *deployment* database remains R8 scope, §19.4 / §20.3.)
- Chart library: hand-rolled SVG is the v1 choice (§22.6); Recharts is the
  named fallback if interaction requirements grow beyond stat tiles and bar
  charts.

## 23. Modules — what an install runs, and how a second product arrives

*"Module" in this section means a **product** — IRB Review, Consent — not a
Python module. Where both senses appear together (`src/modules/` holds the
product machinery; §21.8 names the `telemetry` package for a Python-level
shadowing reason) the surrounding sentence says which is meant.*

### 23.1 Goal

Sell more than one product out of one codebase, one database and one image,
without either of the two failure modes: a customer who bought one product
finding another one's endpoints, and a customer who bought both needing two
deployments. The six stages (§5) are IRB Review's spine; the module system is
what mounts them, and what would mount something else beside them.

### 23.2 Two facts, two mechanisms, one conjunction

| Fact | Mechanism | Where |
|---|---|---|
| the code is present | discovery — bundled in the release, or a pack under `<data dir>/modules/` | `modules/registry.py::discover` |
| the institution is entitled | one row in `module_entitlements` (migration 0032) | `modules/entitlement.py::is_enabled` |

`registry.active()` is the conjunction and the only question `src/app.py`
asks. Keeping the two apart is what lets one design serve both delivery
stories: on the desktop a pack arrives and *then* somebody enables it; in a
container an image update delivers the code and the entitlement row was
already there.

**Absence of a row means OFF.** Nothing is seeded. A customer who did not buy
Consent has its code on disk (it is bundled) and no row, which is off — the
same state as never having heard of it. The one exception is first run:
`activation.ensure_first_run_entitlement` switches IRB Review on for an
install that has never decided about it, wired at all four call sites that
mint the first administrator, because migration 0032 seeds nothing and a fresh
install would otherwise have an administrator and no product.

**A disabled module answers 404, not 403.** Nothing is mounted, so there is no
route to refuse. This is deliberately stronger than a gate: a 403 tells the
caller the feature exists, which is precisely the fact an institution that did
not buy a module must not learn. It holds for a system administrator too,
because absence cannot make an exception for anybody.

Mounting happens once, at app construction — discovery imports code, and
FastAPI has no supported unmount — so **enabling takes effect at the next
process start**, and the endpoint's response says so.

### 23.3 A module is a descriptor, not a directory

`ModuleDescriptor` (`src/modules/__init__.py`) carries id, display name,
routers, `NavEntry` list, and an optional `migrations_dir`. `modules/
irb_review.py` names the router objects `api/` already defined and `app.py`
already mounted: extracting a module system from a one-module application was
affordable only because it cost zero file moves, and `tests/modules/
test_registry.py::test_the_irb_review_descriptor_moved_no_files` keeps that
promise honest. Its `migrations_dir` is `None` — IRB Review's tables were
created by the core chain, migrations 0001–0031, and always will have been;
moving them into a module-owned chain would mean rewriting migration history
that has already run on live installs.

**Consent is the second module, and a shell on purpose** (`src/modules/
consent/`): one table (`consent_documents`), one endpoint reporting
`state: "shell"`, and its own alembic chain (`c001`). No consent product
decision is taken there — a schema guessed now is a migration to be undone
later on installs that already ran it. What it is *for* is that the module
machinery has a real subject: `install → migrate → enable → disable →
re-enable` runs against a real descriptor rather than a test double.

### 23.4 Delivery: bundled and installed

Bundled code lives in `src/modules/<id>/` and ships in the release. An
installed pack lives under `registry.installed_root()` — `MODULES_DIR`, else
`IRB_DATA_DIR/modules`, else `STORAGE_DIR/modules`, and `~/Library/
Application Support/IRB Explorer/modules` on macOS — never inside the signed
app bundle.

**Bundled beats installed**, so a release that starts bundling what a customer
had installed serves the release's copy, and a directory dropped into the data
dir cannot substitute its code for a bundled module's. An installed pack is
imported **by file location** under a private module name; putting
`installed_root()` on `sys.path` would let a pack named `consent` claim that
top-level name for the whole process — the same shadowing problem
`PYTHONPATH=src` and the `telemetry` rename exist to avoid. A pack that will
not import is logged and skipped: an install with a half-downloaded Consent
must still serve IRB Review.

The pack format, the catalog entry shape and `MODULE_CATALOG_URL` are
documented for module authors in `docs/MODULE_PACKS.md`; `src/modules/pack.py`
and `corpus/module_catalog.yaml` are the source of truth.

**In a container, an image update is the install** — the claim the two routes
exist for, and the one worth testing rather than asserting. Verified
2026-09-05 against a locally built runtime image (linux/arm64): with
`/var/lib/irb-explorer/data/modules` absent, both bundled modules are
discovered; nothing mounts until an entitlement row says so; enabling Consent
applies its chain under `alembic_version_consent` and leaves core's
`alembic_version` where it was; disabling unmounts the routes and drops
nothing. `tests/modules/` (156 tests) also passes inside a bare
`python:3.12-slim`. The image declares one `VOLUME`, at
`/var/lib/irb-explorer/data` — the directory the deployment already persists
and the parent of the modules dir. A nested volume on `.../data/modules`
would be mounted over the operator's own mount of that parent, stranding
installed packs; the Dockerfile records that reasoning where the decision is.

### 23.5 The install gateway

`modules/pack.py::install_module_pack` is the only way a module's code reaches
disk — the fourth gateway in this codebase, and there for the same reason as
the other three: the way an unverified archive gets installed is never a
decision somebody makes, it is a second code path that skipped a check the
first one does.

Verified in this order, all before anything existing is touched:

1. **Provenance** — a URL install requires a pinned SHA-256 in the catalog,
   refused in the gateway rather than at a caller. The unpinned allowance is
   local-file only, for an archive an administrator carried to the machine.
2. **The checksum**, whenever the catalog pins one, including on a
   hand-delivered file and on a reinstall or upgrade of a version already
   installed.
3. **The archive**: format, and every member a regular file or directory
   landing inside the destination (`archives.extract`).
4. **The layout**: a package root, and `migrations/` carrying version scripts
   only — an `env.py` inside a pack is a route to the core chain's version
   table.

Only then is the existing install replaced by rename, in a window where
nothing can fail. `tests/modules/test_install_gateway.py` enforces the
gateway the way `test_record_event_is_the_only_writer_in_src` enforces the
audit log: no other file in `src/` may unpack an archive, write into the
modules directory, or put a path on `sys.path`, and a fourth rail reads the
gateway's own AST so the checksum cannot become conditional without failing.

**What a pin does not buy.** It proves the bytes are the ones the catalog
named. It does not prove the catalog is ours, and it does not make the code
safe — the pack is imported into this process and its migrations run against
the institution's database. **Signing is the next layer and is deliberately
out of scope.** Until it exists the trust boundary is whoever controls the
catalog URL, which is why re-pointing it is a system-administrator action.

### 23.6 Module-owned migrations — a second chain, never a branch

`modules/migrate.py::upgrade_module` runs a module's version scripts under
`alembic_version_<module id>`, through the one shared env at `src/modules/
_alembic/`, on a connection from the app's own engine. Not an alembic branch:
branches share a single version table and need merge revisions, so a customer
with Consent and a customer without would be running different graphs through
the same row. `alembic upgrade head` moves core and nothing else — a module's
schema is applied by enabling it.

Transaction handling is alembic's. An outer `engine.begin()` was tried and was
worse: on SQLite, DDL outside pysqlite's implicit transaction meant a
mid-chain failure rolled back the version stamps and left the tables, so every
retry died on "table already exists". What is guaranteed instead is weaker and
true — the revision that failed is never recorded, and what is recorded
matches what is on disk, so a fixed pack resumes. Activation flips the
entitlement only after the chain returns, so **a partly-applied chain leaves
the module off**: half-migrated is never a state the application runs in.

**Six** rails (`tests/modules/test_structural_rails.py`, one test each, named
`test_rail_*`) hold the separation, asserted against the code as written
because each is a claim about migrations that will already have run on live
installs by the time it is wrong:

1. every table a module owns carries its module's prefix (`consent_`);
2. no core migration references a module table;
2b. no core model declares a foreign key to one;
2c. no core model declares one — 2, 2b and 2c are the failure that could only
   ever appear in the field, since on the machine doing the reviewing every
   module is present, and they are three separate rails because a migration, a
   relationship and a table declaration are three different ways to write the
   same entanglement;
3. every module chain has its own version table;
3b. a module chain is not a branch of the core chain.

*This said "three rails" until 2026-09-05, counting 2/2b/2c and 3/3b as one
apiece. The file has always had six, plus `test_the_rails_have_something_to_
check` — a guard that fails if the walk finds no modules to check, so an empty
sweep cannot pass as a clean one.*

Plus three absences held by text: no pack ships its own alembic env, there is
no `downgrade_module`, and nothing outside a module's own downgrade drops its
tables.

### 23.7 Nothing drops a module's tables

Disabling unmounts routers. Uninstalling removes code. Neither touches schema,
and the entitlement row keeps the installed version, so a reinstall **resumes
rather than restarts** — and the data a determination relied on is still there
to explain it. Retention governs how long anything is kept; uninstalling is
not retention. This is the same rule documents live under (CLAUDE.md,
"Documents are removed, never deleted").

**Uninstalling a bundled module.** Its code is in the release: unremovable in
the signed `.app`, wrong to delete anywhere else. So the removal is made real
in every sense the institution can observe — `registry.mark_uninstalled`
writes a marker, discovery skips the module, nothing mounts, the endpoints
404, and the admin screen says "not installed". IRB Review is
`PERMANENT_MODULE` and behaves identically from outside; a 409 telling an
administrator that the product in front of them cannot be switched off is an
argument, not a product, and that the release still carries the bytes is our
release-engineering detail.

### 23.8 The catalog, and who may see or change it

`corpus/module_catalog.yaml` is the release's default answer — vendor-owned
and release-managed, the same class as `corpus/ml_packs.yaml`. `catalog_url`
in that file, overridden by `MODULE_CATALOG_URL`, is the live one: `POST
/api/admin/modules/catalog/refresh` fetches it (capped at 256 KB), validates
it through `ModulePackSpec` (`extra="forbid"`) and only then replaces the
cached copy beside the installed packs — validate-before-replace again,
because a refresh that breaks the module screen also breaks the way back. An
air-gapped install points at nothing and installs from files; that is a
configuration, not an error.

**The whole catalog is listed to every administrator, including modules the
institution has not bought.** That reverses the earlier rule that the list
must not reveal what was purchased: showing an administrator a module they do
not have is how they learn it exists.

**Each row reports five facts separately**, because a combined status is
exactly what hides which one is false:

| Fact | What it answers | The fix when it is false |
|---|---|---|
| `installed` | is the code here and not removed | a deployment, or the pack |
| `code_present` | is the code reachable at all, whatever an administrator did | a deployment (only this one) |
| `enabled` | is there an entitlement row saying yes | a click |
| `availability` | has anybody ever decided about this module | a purchase order |
| `installable` | could a pack for it be installed *here* | a later release |

`code_present` and `installed` differ on exactly one kind of row — one an
administrator removed — and that difference is what tells a removal needing
the pack back from one needing a click. Without it the screen had to treat
both as terminal, which made Remove a one-way door out of IRB Review: its code
ships in the release, so there is no pack to reinstall from. `installable` is
false for a catalog entry a later release will carry; both install endpoints
404 for it, so it is what the screen must not offer a button for.

The response carries no URL, no checksum and no pricing; `url_installable` is
one bit, and the key set is pinned by test so a field cannot join it without
somebody deciding to.

**An unowned row is greyed and its action asks rather than operates** — "Add
to this install", not "Enable". That is presentation and nothing else: the
control stays live, because enabling is what CREATES ownership and greying out
the one button that ends the greying would be a dead end. Nothing on the
server consults `availability`.

**A module whose migrations refuse is a 422 carrying alembic's own words**, not
a 500. Install → migrate → entitle means that failure leaves the module off and
the app serving, so nothing broke; `activation.ModuleMigrationError` is the
type that lets the API say so while every genuine bug keeps its 500, and the
revision that refused is the only part of it the operator can act on.

| Surface | Gate |
|---|---|
| read the catalog (`catalog_router`) | `require_any_module_admin()` |
| enable, disable, install, install-from-file, uninstall, catalog refresh | `require_system_admin()` |
| a module's own routes (e.g. `/api/consent/*`) | `require_module_member(Module)` on the module's router |

`require_super_admin` would be wrong for the writes in the other direction:
the vendor axis is time-limited setup and diagnostics, and an institution must
not need the vendor on the phone to switch on a product it bought.

**Visible is not reachable**, and that half is what the tests pin: an unowned
module is not entitled, is therefore not in `registry.active()`, is therefore
never mounted, and 404s for everyone including a system administrator.

### 23.9 Audit and navigation

`module.enabled`, `module.disabled`, `module.uninstalled`,
`module.migration_failed` (activation), `module.installed`,
`module.install_failed` and `module.catalog_refreshed` (the admin API) are all
**install-scoped** in `audit/scope.py`, despite naming a module in their
payload — which products an install runs is a fact about the install, and the
act is a system administrator's. Scoping them to the module would show
Consent's own admin the record of Consent being enabled while hiding it from
the system administrator who enabled it.

`GET /api/modules` is the nav surface: the active modules **this caller holds
a role in**, with each descriptor's `NavEntry` list. It replaced a frontend
map of modules and routes that knew nothing about entitlement and so offered
links to routes that 404'd. Hiding a link is not a security control — the
module's routes gate themselves — but showing one the server would refuse is a
broken product.

### 23.10 Open dependencies

- **Signing** (§23.5) — a pinned checksum proves provenance from the catalog,
  not that the catalog is ours. Until pack signing exists, whoever controls
  `MODULE_CATALOG_URL` is the trust boundary.
- **Hot mount** — enabling a module takes effect at the next process start.
  Live mounting would need FastAPI unmount support the framework does not
  have; a restart is the honest answer and the API says so.
- **The second module's product decisions** — Consent's schema beyond
  `consent_documents` waits on documents that have not arrived (§23.3).

---
