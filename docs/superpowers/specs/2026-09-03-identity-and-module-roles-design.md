# Identity, module roles, and a mock IdP (design spec)

**Date:** 2026-09-03 · **Status:** approved for planning · **Scope:** pieces
**B + C + D + E-shell** of a five-part restructure. **Migration 0028**
replaces `users.role` with per-module roles and adds time-limited vendor
elevation; **0029** adds module entitlement. The Consent module arrives as a
shell whose only job is to prove the seam is real.

## 0. Why this is only part of the ask

The request that produced this spec described five things: fix branding,
make modules sellable separately, collapse the login, add a vendor tier, and
mock the institution's SSO. Those are not one change.

| | Piece | Depends on | Status |
|---|---|---|---|
| **A** | Fix branding | — | **done**, commit `626ea66` |
| **B** | Identity: one login, 3 roles, vendor tier | — | **this spec** |
| **C** | Mock IdP as a separate local DB | B | **this spec** |
| **D** | Module system: install/remove, entitlement | B | **this spec** |
| **E-shell** | Consent module, shell only | D | **this spec** |
| **E** | Consent module, for real | E-shell | its own cycle; documents pending |

A is finished and unrelated to the rest: branding waited for a page's network
to go quiet, which an institutional site never does, and the "is a browser
installed" check ignored the build Playwright had pinned. Both are fixed and
verified end to end against a real site.

B, C and D are one restructure. An earlier draft deferred D on the argument
that building entitlement on a guessed identity model is expensive rework.
That argument expired the moment identity was designed, and it was the only
argument — so D is here.

**E-shell is in scope because D cannot be tested without it.** A module system
with exactly one always-present module exercises none of its own machinery:
nothing installs, nothing mounts, nothing is refused. The Consent shell is not
a preview of the Consent product. It is D's only real test.

## 1. Decisions taken, and by whom

Six choices shape everything below. Recording them because at least one
reverses a documented SME decision, and a reversal that leaves no trace looks
later like an accident.

1. **The vendor tier is a local super-admin, per install.** No vendor server,
   no cross-institution view, no tenant model. Each institution runs its own
   copy.
2. **Three roles: super-admin / admin / analyst.** `reviewer` is folded into
   admin. **This reverses SME ask 4.3 Q2** (2026-08-15), which asked whether a
   subject-matter reviewer should be distinct from a system administrator and
   answered "Yes" — the reasoning being that at an IRB the person who
   administers the software is not the person who decides what it is taught,
   how letters read, or which institutional documents it may consult. Reversed
   on the product owner's explicit call, 2026-09-03, after the constraint was
   put to them. **Consequence: an institution admin regains control of what the
   model is taught.** If the SMEs are still owners of that question, this needs
   to go back to them.
3. **One login page for every role.** First-run setup disappears permanently
   once an admin exists.
4. **Roles are per-module**, not global. An analyst on IRB Review has no
   access to Consent unless separately granted.
5. **Super-admin is granted by the institution's admin, time-limited.** No
   standing vendor access, no seeded vendor account, no build-time backdoor.
6. **SAML is a slot, not a stub.** A provider seam is built now; SAML is
   written when there is a real IdP to test against.
7. **IRB Review's code is always present**, switched on or off. It never
   installs and never unmounts its files. Consent is the first module that
   genuinely arrives from outside.
8. **Modules install like ML packs**, into `<data dir>/modules/`. On the
   container the same module arrives by updating the image, which is why code
   presence and entitlement are two separate facts (§7).
9. **A module owns its database tables**, carrying its own migrations under
   its own alembic version table. Chosen 2026-09-03 over shipping module
   tables in the core chain. It is the riskier option and was taken with that
   named; §7 is mostly the rails that make it survivable.
10. **Enabling a module is a super-admin action.** That is the commercial
    control — the vendor turns on what the institution bought. No licence
    keys, no phone-home, nothing to check at runtime but a row.

### On (6), explicitly

Building SAML blind produces code that looks finished and fails on first
contact: attribute names, NameID format, signing and encryption choices, and
metadata exchange are all per-IdP. What makes SAML cheap later is the seam —
one class and one settings block, no restructuring of sessions, roles, or
gates — not a speculative implementation written against no counterparty.

## 2. Data model

Migration **0028_identity_and_module_roles**.

### `users` loses `role`

Role stops being a property of a person and becomes a property of a person
*in a module*. `users` keeps identity only: `subject_id`, `email`,
`display_name`, `institution`.

### `Module` enum — an identifier, not an entitlement

```
irb_review | consent
```

Whether a module is entitled and installed is `module_entitlements`' question
(§7). This enum only says which module a role is scoped to — a role may be
granted for a module that is not currently enabled, and simply does nothing
until it is.

### `user_module_roles`

```
user_id      FK users
module       Module          ("irb_review" | "consent")
role         ModuleRole      ("admin" | "analyst")
granted_by   FK users
granted_at   datetime
UNIQUE (user_id, module)
```

`ModuleRole` has **two** values. Super-admin is deliberately absent, because
it is not module-scoped — it is install-wide and temporary, and modelling it
here would make "permanent vendor access" representable.

### `super_admin_grants`

```
user_id      FK users
granted_by   FK users        (the institution's admin)
reason       text            NOT NULL — surfaces in the audit trail
granted_at   datetime
expires_at   datetime        NOT NULL — there is no permanent grant
revoked_at   datetime | null
```

An unexpired, unrevoked row **is** the privilege. There is no boolean that can
drift out of sync with it, and a non-nullable `expires_at` makes "forever"
unrepresentable rather than merely discouraged.

### `module_entitlements` — migration 0029

```
module       Module          PRIMARY KEY
enabled      bool            NOT NULL
version      text | null     the installed pack version, null when bundled
enabled_by   FK users        the super-admin who turned it on
enabled_at   datetime | null
```

Deliberately separate from migration 0028. Identity and entitlement answer
different questions and one must be revertible without the other.

### Migration behaviour

`reviewer` disappears from `UserRole`. Any existing reviewer maps to
`irb_review:admin`. Verified 2026-09-03: both live databases hold exactly one
`admin` and zero reviewers, so this is a no-op in practice — but it must still
be written correctly for an older install.

## 3. The provider seam

One protocol, three implementations, with a fourth slot reserved.

```python
class AuthProvider(Protocol):
    name: str
    def begin_login(self, request) -> Response: ...
    def complete_login(self, request) -> ExternalIdentity: ...
```

`ExternalIdentity` is the entire contract between a provider and the rest of
the system: `subject_id`, `email`, `display_name`, `groups: list[str]`.
Nothing provider-specific escapes past it.

**Role mapping lives outside the providers.** One module maps
`groups → {Module: ModuleRole}`, driven by a settings table an admin edits
(`"irb-analysts" → irb_review:analyst`). Written once, reused by every
provider. This is what makes the SAML slot cheap: a SAML provider has one job,
producing an `ExternalIdentity`.

**Provider selection** is `AuthSettings.provider ∈ {mock, oidc, local}`:

- `mock` — the demo default
- `oidc` — the customer path
- `local` — demoted to offline single-user fallback

The login page names the active provider, so a demo cannot silently exercise a
different path from the one that ships.

## 4. The mock IdP

A genuine in-process OIDC provider serving `/mock-idp/authorize`, `/token`,
`/userinfo`. Its users live in **their own SQLite file** at
`<data dir>/mock-idp.db`:

```
idp_users(subject_id, email, display_name, password_hash, groups)
```

Separate from the app database on purpose. That separation is the point: you
can add a user to "the directory" without touching app data, and the app
learns about them only through claims — which is exactly how the real
integration will behave.

**The real OIDC round trip, not a shortcut.** A mock that skips
redirect/code/token/claims rehearses nothing. In-process means no network, so
it still works on a client's guest wifi.

**A user-management screen is in scope.** Without it, demo preparation means
editing SQLite by hand, which makes the mock a liability rather than an asset.

## 5. Login and first run

`/login` renders whatever the active provider needs — a redirect for
`mock`/`oidc`, a username-password form for `local`. Sessions are unchanged
(`user_sessions`, migration 0017); only the way identity arrives changes.

First run differs by provider:

- **`mock`** — setup creates the first admin twice over: an `idp_users` row in
  the mock IdP, and a `users` row with `admin` on every installed module.
  Setup then 404s permanently, and even the first admin signs in through the
  OIDC dance. The demo rehearses the real flow from the first login onward.
- **`oidc`** — nobody is created locally. Reuses the existing
  `BOOTSTRAP_ADMIN_EMAIL` mechanism: the first federated identity matching that
  address is granted admin. Everyone after is granted by an admin.
- **`local`** — unchanged.

## 6. Super-admin elevation

Checked **per request**, never cached into a session, so revocation takes
effect immediately rather than at next login.

**Flow:** Admin → People → Vendor access. The institution's admin picks a
user, types a reason, and chooses a duration from a bounded set — 1 hour,
8 hours, 7 days. There is no "never expires" option.

**Audit events**, following existing namespacing:
`auth.superadmin_granted`, `auth.superadmin_used`, `auth.superadmin_revoked`.
The `_used` event is the one a security reviewer cares about: it records that
vendor access was not merely available but exercised, and on what.

An earlier draft listed a fourth, `auth.superadmin_expired`. There is no
emitter for it and there should not be: expiry is a clock fact, not something
anyone performs, and a background job existing only to log it would be the
wrong shape. `_used` says when access was exercised and `expires_at` says when
it lapsed, which is the whole question.

**Scope is deliberately narrow.** Super-admin gets install-wide setup and
diagnostics, plus enabling and disabling modules (§7). It is **not** a
super-analyst: no access to submissions, findings, or letters. Vendor access to
subject data should be a louder, separate decision than this one.

**A banner on every page while elevated**, naming who granted it and when it
expires. Vendor access to a system holding human-subjects data must never be
ambient.

## 7. The module system

### Two facts, not one

A module is active only when **its code is present** and **it is entitled**.
Keeping these separate is what lets one design serve both deployments.

| Route | Where the code sits | Who arrives this way |
|---|---|---|
| **Bundled** | inside the `.app` or the container image | IRB Review, always; any module added in a future release |
| **Installed** | `<data dir>/modules/` or a mounted volume | Consent, the first real install |

On the container, "an update that adds a new module" is just a new image: the
code becomes present and the switch turns it on. The pack installer is the
desktop route and still works in a container against a mounted volume. Both
end in the same state, so nothing downstream needs to know which happened.

### A module is a descriptor, not a directory

```python
@dataclass(frozen=True, slots=True)
class ModuleDescriptor:
    id: Module                     # irb_review | consent
    display_name: str
    routers: list[APIRouter]
    nav: list[NavEntry]
    migrations_dir: Path | None    # None for a module that owns no tables
```

**IRB Review does not move on disk.** Its descriptor points at `src/review`,
`src/triage`, `src/kb` and the rest where they already are. Extracting a
module system from a one-module app is only affordable if it costs zero file
moves, and a descriptor buys the seam without the churn.

The registry discovers descriptors from both roots, bundled first. A disabled
module's routers are **never mounted**, so its endpoints 404 rather than 403:
a 403 tells an attacker the feature exists, and tells a customer they are
missing something they did not buy.

**404 and 403 divide on knowledge, not on permission.** A caller with no role
in a module gets 404 — they should not learn it exists. A caller who *is* in
the module but lacks admin there gets 403, because they already know it
exists and a 404 would only make a real permission problem look like a bug.

### Activation order is the mitigation

Install code → run the module's migrations → **then** flip the entitlement
row. The flip is the commit point.

A migration that fails leaves the module **inactive**, not the app broken: no
router mounted, no nav entry, and a failure reported the way a failed pack
install is. What remains in the database is some unused tables, which are
inert. This is the whole answer to "two migration chains can leave a database
half-migrated" — the half-migrated state is never a state the application
runs in.

### Removal never drops tables

Disabling unmounts routers and touches no schema. Uninstalling removes code
and leaves both the tables and the version row, so a reinstall resumes rather
than restarts.

This is the same rule as documents-are-removed-never-deleted, for the same
reason: data a determination relied on keeps its evidence. Retention, not
deactivation, is what governs how long anything is kept.

**Reinstalling an older version is refused** — its head is behind the recorded
version row, and silently downgrading a customer's schema is how data
disappears.

### Module-owned migrations

Each module ships **only version scripts**. One shared `env.py` stays in core,
so a pack contains no alembic plumbing to get wrong:

```
src/modules/_alembic/env.py          core, shared by every module
modules/consent/migrations/c001_*.py the pack ships this and nothing else
```

The runner builds a `Config` at activation time with `script_location` on the
shared env, `version_locations` on the module's scripts, and — the load-bearing
part — **`version_table` set per module**.

**Separate version tables, never an alembic branch.** Branches share one
version table and need merge revisions, which is exactly the entanglement to
avoid. Separate version tables means the chains never interact at all.

Verified against a real core-chain database, 2026-09-03:

| | |
|---|---|
| Module chain applies under `alembic_version_consent` | yes |
| Core `alembic_version` afterward | unchanged |
| Module table foreign key → core `users.id` | works |
| Core `upgrade head` afterward | a no-op |
| Module downgrade | drops only its own table |

### Three structural rails

In the style of `test_record_event_is_the_only_writer_in_src`:

1. **Module tables are prefixed** (`consent_*`). Two modules cannot collide,
   and a core migration touching a module table fails the suite.
2. **No core → module foreign key.** A module may reference `users`; core may
   never reference a module, because the module may not be installed. This is
   the one rule that, if broken, makes core migrations fail on a customer who
   did not buy the module — a failure that would appear only in the field.
3. **Every module chain has its own `version_table`**, never a branch of the
   core chain.

### Validate before replace — a prerequisite, not a follow-up

The ML-pack installer currently removes the existing component *before*
validating the new archive, so a rejected install destroys a working one. That
already cost a working embedding pack an afternoon.

Under D that same code path installs **modules**. A failed Consent install
wiping a working IRB Review is a materially worse outcome than a lost model
file, so the fix — validate, stage, then swap — lands as part of D rather than
after it.

### Frontend

Nav is data, from `GET /api/modules`: enabled modules only, each with its
display name and entries. The frontend gains no knowledge of which modules
exist, which is what stops "hide the Consent tab" from being a client-side
lie.

## 8. The Consent shell

A descriptor, one router, one nav entry, one placeholder page, and `c001`
creating a single `consent_documents` table.

That is deliberately almost nothing. Its purpose is to be **the thing that
gets installed**, so the following are exercised by a real module rather than
by a test double:

- install → migrate → enable → disable → re-enable
- a migration that raises, leaving entitlement off and the app running
- an `irb_review` analyst denied on `consent`
- reinstalling an older version, refused
- uninstall, then reinstall, resuming rather than restarting

**No Consent product decisions are taken here.** Drafting consents, auditing
old consents for contactability, and non-compliance handling all wait for the
documents that are coming. Anything this shell asserts about them would be a
guess that later reads as a requirement.

## 9. Blast radius, and why it is 11 decisions rather than 43

Measured 2026-09-03:

| | Count |
|---|---|
| `require_admin` call sites | 43 |
| `require_content_reviewer` | 5 |
| `UserRole.` references | 10 |
| Frontend role checks | ~45 |

43 sounds like 43 decisions. It is not: the sites cluster by file, and each
file is one `APIRouter` with one prefix. Every route in a router shares a
scope, so the decision is **per router**.

| Router | Sites | Scope |
|---|---|---|
| `settings.py` | 8 | install |
| `brand_routes.py` | 5 | install |
| `mlpacks.py` | 5 | install |
| `environment.py` | 4 | install |
| `signal.py` | 3 | install |
| `audit.py` | 3 | install |
| `documents.py` | 3 | **irb_review** |
| `users.py` | 2 | install |
| `retention.py` | 2 | install |
| `kb.py` | (reviewer) | **irb_review** |
| `learning.py` | (reviewer) | **irb_review** |

Ten of eleven are install-wide. The three module-scoped routers are the
obvious ones — knowledge base, calibration, and submission documents all
belong to IRB Review.

**Gate at the router, not the route.** FastAPI supports it and the codebase
already does it (`feedback.py` mounts `dependencies=[Depends(...)]` on the
router):

```python
router = APIRouter(prefix="/kb",
                   dependencies=[Depends(require_module_admin(Module.IRB_REVIEW))])
```

Most of the 43 per-route decorations then **delete** rather than being
rewritten. A router's access rule is stated once and readable without reading
its routes.

Two new dependencies replace `require_admin`:

- `require_module_admin(Module)` — module-scoped
- `require_install_admin()` — admin of any module, for genuinely install-wide
  surfaces

**Caveat:** a router with mixed scope would still need per-route gates. None
is apparent from the prefixes, but uniformity must be *verified* per router
during implementation, not assumed. A mixed router keeps route-level gates and
the structural test allows it explicitly.

## 10. Testing

**Structural tests**, in the style of
`test_record_event_is_the_only_writer_in_src`:

- No route or router uses the bare `require_admin`
- Every admin router declares a scope at the router level

**`test_reviewer_role.py` is deleted, and replaced** — not simply removed. Its
successor asserts the reversal was deliberate: that `reviewer` no longer
exists, and that Knowledge Base and Calibration are admin-gated. A deleted
test with no successor is how a decision quietly becomes an accident.

**The mock IdP is the unlock for auth coverage.** `tests/auth/` is thin today
because exercising a real flow needed an IdP. New coverage:

- claims → roles mapping, including a group that maps to nothing
- per-module gates: an `irb_review` analyst is **denied** on `consent`
- grant expiry exactly at the boundary
- revocation taking effect on the next request, not the next login
- first-run under each provider

**Module coverage rides on the Consent shell**, not on a test double, for the
reason it exists at all (§8). Two of its cases are the ones worth naming:

- **A module migration that raises** must leave entitlement off and the rest
  of the app serving. This is the case that justifies the activation ordering,
  and the one that would otherwise be discovered at a customer site.
- **A disabled module's endpoints 404**, not 403. Asserted, because the
  natural implementation of a permission check produces 403 and it takes a
  test to keep the distinction.

The three structural rails in §7 are tests, not review conventions.

## 11. Out of scope

- **The Consent product** — everything past the shell waits for the documents
  that are coming (§8)
- **SAML** — a slot, written when an IdP exists to test against
- **Licence keys and any runtime licence check** — enabling a module is a
  super-admin row and nothing more (decision 10)
- **Dropping a module's tables on uninstall** — deliberately never (§7)
- **Pruning stale Playwright browser builds** — piece A left ~550 MB of
  superseded chromium on any machine that had an older build; real, small,
  and unrelated
- **Multi-tenancy** — explicitly rejected; the vendor tier is per-install
