# Identity, module roles, and a mock IdP (design spec)

**Date:** 2026-09-03 · **Status:** approved for planning · **Scope:** pieces
**B + C** of a five-part restructure — the identity layer only. **Migration
0028** replaces `users.role` with per-module roles and adds time-limited
vendor elevation.

## 0. Why this is only part of the ask

The request that produced this spec described five things: fix branding,
make modules sellable separately, collapse the login, add a vendor tier, and
mock the institution's SSO. Those are not one change.

| | Piece | Depends on | Status |
|---|---|---|---|
| **A** | Fix branding (Playwright build mismatch) | — | separate, diagnosed, not specced |
| **B** | Identity: one login, 3 roles, vendor tier | — | **this spec** |
| **C** | Mock IdP as a separate local DB | B | **this spec** |
| **D** | Module system: install/remove, entitlements | B | its own cycle |
| **E** | Consent module | D | its own cycle; documents pending |

B and C are one subsystem and are specced together. **D is deliberately not
here.** Entitlement — whether a module is licensed and installed — is a
different question from who has what role in it, and building entitlements on
a guessed identity model is the expensive mistake this ordering avoids.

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

Whether a module is licensed and installed is piece D's question. This enum
only says which module a role is scoped to.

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
`auth.superadmin_granted`, `auth.superadmin_used`, `auth.superadmin_expired`,
`auth.superadmin_revoked`. The `_used` event is the one a security reviewer
cares about: it records that vendor access was not merely available but
exercised, and on what.

**Scope is deliberately narrow.** Super-admin gets install-wide setup and
diagnostics, plus enabling/disabling modules when D lands. It is **not** a
super-analyst: no access to submissions, findings, or letters. Vendor access to
subject data should be a louder, separate decision than this one.

**A banner on every page while elevated**, naming who granted it and when it
expires. Vendor access to a system holding human-subjects data must never be
ambient.

## 7. Blast radius, and why it is 11 decisions rather than 43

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

## 8. Testing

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

## 9. Out of scope

- **Module entitlement** (install/remove/licensing) — piece D
- **The Consent module** — piece E
- **SAML** — a slot, written when an IdP exists to test against
- **Branding fix** — piece A, unrelated to identity
- **Multi-tenancy** — explicitly rejected; the vendor tier is per-install
