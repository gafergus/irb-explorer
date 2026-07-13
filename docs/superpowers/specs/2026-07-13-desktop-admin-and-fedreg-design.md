# Desktop admin access + Federal Register drift check

Date: 2026-07-13
Status: Approved

## Problem

1. The packaged `.dmg` cannot reach the admin panel. `src/desktop/main.py`
   sets `AUTH_ENABLED=false`, which routes every request through
   `_dev_user()` (`src/auth/dependency.py`). That implicit user is only
   promoted to admin when `BOOTSTRAP_ADMIN_EMAIL` is set, and the desktop
   never sets it — so the implicit user is `role=user`, every
   `/api/admin/*` call 403s, and `AdminPage` renders "Admin only". SMEs
   cannot install ML packs or test the admin panel at all.
2. `.env`-style settings (Anthropic key, LLM provider/model, feature
   flags) are only editable at first run, not afterward, from inside the
   app.
3. No mechanism exists to watch for upcoming 45 CFR 46 / 21 CFR 50 / 21
   CFR 56 changes ahead of the eCFR text itself landing — the Federal
   Register publishes proposed/final rules before eCFR reflects them.

## Design

### 1. New `AUTH_MODE` — `oidc` | `local` | `disabled`

`AUTH_ENABLED` is kept as a back-compat shim (`true`→`oidc`,
`false`→`disabled`) so existing tests and `make dev` are untouched.
Desktop sets `AUTH_MODE=local`.

`local` mode adds real username/password auth:

- `hashlib.scrypt` for password hashing — no new binary dependency, to
  avoid adding another C extension to an already-fragile PyInstaller
  bundle.
- A `user_sessions` table (not a signed cookie) — `user_id`,
  `token_hash`, `created_at`, `expires_at`, `revoked_at` — for real
  logout/revocation. HttpOnly, SameSite=Lax cookie.
- Migration `0017`: `users.username` (unique, nullable),
  `users.password_hash` (nullable), `user_sessions` table.
- Routes: `POST /api/auth/local/login`, `POST /api/auth/local/logout`.

### 2. First-user-is-admin, structurally

The desktop `/setup` flow becomes two steps: **create admin**
(username, password, confirm — no defaults, no pre-fill) then the
existing Anthropic-key/offline step. Admin creation is enforced by
"zero users exist", not by an email-match promotion that can silently
no-op (unlike today's `maybe_grant_bootstrap_admin`).

`POST /api/desktop/setup-admin` is **self-closing**: 409 once any user
row exists. It is not a standing unauthenticated admin-creation
endpoint.

`/api/desktop/*` is mounted only when `AUTH_MODE=local` — today it's
registered unconditionally, which would expose an unauthenticated
`/api/desktop/configure` on a server deploy running `AUTH_ENABLED=true`.

Recovery: `IRB Explorer.app/Contents/MacOS/irb-explorer --reset-admin`
clears credentials + sessions so setup reappears. No in-app reset flow,
no secret questions.

### 3. `/api/admin/brand/*` gets real auth

Currently gated only by the `BRAND_ADMIN_ENABLED` env flag
(`OPEN-B1` in `src/web/brand_routes.py`), with no auth dependency at
all. Add `Depends(require_admin)`. Retires `OPEN-B1`.

### 4. In-app environment settings — typed allowlist, not raw editing

`src/settings/environment.py`: a declarative registry (key, type,
default, validator, description, `secret?`, `requires_restart?`).
Persists to the existing encrypted `app_settings` store under a new
`ENVIRONMENT` settings group. Unknown keys are rejected by construction
— there is no raw key/value editor.

Covers: Anthropic key + offline toggle (changeable after first run, not
just at setup), LLM provider/model settings, `BRAND_ADMIN_ENABLED`,
`PHI_LLM_VERIFICATION_ENABLED`. Surfaces as a new **Environment** tab in
`AdminPage`, reusing the existing `SECRET_FIELDS` masking.

### 5. The Anthropic key never ships in the bundle

Confirmed today: `.env` is absent from the PyInstaller spec's `datas`
and is gitignored. Making it structural:

- `Settings` sets `env_file=None` when frozen (`sys.frozen`), so a
  bundled `.env` couldn't be read even if one appeared.
- A test walks the spec's `datas` list and fails on any `.env` entry.
- `.env.example` gains a comment: the packaged app reads config from
  the per-user data dir, never from `.env`.

### 6. Federal Register drift check — comparison only

Mirrors `src/ecfr_mcp/` exactly: a vendored `src/federal_register_mcp/`
stdio MCP client, driven by `scripts/check_federal_register.py`, wired
as `make check-fedreg` and folded into `verify-corpus-current` as a
second informational section. Watches Federal Register documents citing
45 CFR 46, 21 CFR 50, and 21 CFR 56 published since the corpus
`pin_date`. **Always exits 0** — drift is informational, never failing
(design.md §13/§14).

Hard boundaries, enforced by test, not just convention:

- `federal_register_mcp` is added to the PyInstaller spec's `excludes`
  (alongside `ecfr_mcp`) — never ships in the `.dmg`.
- A test asserts nothing under `src/` outside
  `src/federal_register_mcp/` imports it — keeps it out of every
  runtime/API path.
- It is never exposed as an LLM tool.
- It reports only; it never writes to `corpus/`.

21 CFR and OHRP guidance are not in the pinned corpus, so hits there are
advisory-only ("Federal Register published something relevant") with no
text to diff against.

## Out of scope

- OIDC server-side login/callback flow (still bearer-token only).
- A general/raw env-var editor (explicitly rejected — allowlist only).
- Automated corpus updates from Federal Register data.
