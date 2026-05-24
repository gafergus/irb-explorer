# Adaptive Institution Branding — Design

**Date:** 2026-05-24
**Status:** Brainstorm → spec (pre-implementation-plan)
**Phase placement:** Parallel non-blocking workstream alongside R2

---

## Context

IRB Explorer is currently shipped with a single neutral shadcn/ui theme.
Every institution that deploys it sees the same chrome — same gray
header, same indigo-leaning primary, same default Inter type. For a
workflow tool that analysts use 6+ hours/day on behalf of their
institution, that's both an adoption risk (the product doesn't feel
"theirs") and a missed opportunity to lower onboarding friction.

The goal is to make the frontend **extremely adaptive to an
institution's branding**, taking the institution's public website URL as
input and producing a complete, accessible theme — colors, typography,
logo, radius/density, and light/dark intent — that the IRB Explorer UI
renders in.

This is a "tier-D maximal skin" goal: not just an accent color, but a
full identity (palette + typography + radius language + logo) that
makes the app feel commissioned by the institution. The system is
**single-tenant** (one deploy per institution) with an **admin preview
UI** so the IRB team can re-extract and iterate on the kit without
redeploying.

Strict accessibility: **WCAG-AA is enforced in code, not deferred to
analyst judgement**. The setup wizard refuses to save a kit with any
failing token; the analyst must accept a suggested substitute or type
their own (which is itself re-checked). This is consistent with
`CLAUDE.md` §3.3's "hard constraints wired into code" principle.

---

## Architecture (three layers)

### Layer 1 — Brand kit (the data)

- Singleton `institution_brand` row (`id = 1`) holds a pointer to the
  active `brand_kit_versions` row.
- `brand_kit_versions` is **immutable, append-only**. Each extraction
  creates a new row; rollback is a one-row update to
  `institution_brand.active_version_id`.
- Logos and font files are stored content-addressed in
  `{STORAGE_DIR}/brand/{sha256}.{ext}` — same pattern as the existing
  `{STORAGE_DIR}/llm/` directory.

### Layer 2 — Extraction pipeline (hybrid scrape + vision)

Five deterministic steps, each audit-logged:

1. **Render** the page with Playwright headless (Chromium).
2. **Scrape** DOM/CSS/manifest for deterministic candidates: favicon
   set, `<link rel="apple-touch-icon">`, `<meta name="theme-color">`,
   computed `font-family` on `<body>` and `<h1>`, OG image, `<script
   type="application/ld+json">` organization name, sampled screenshot
   palette via k-means in HSL space.
3. **Vision LLM call** via the existing gateway
   (`src/llm/client.py`) — Claude vision is given the screenshot **plus
   the scraped candidates** and returns a ranked `BrandKitCandidates`
   JSON (best primary/secondary/accent/text/surface, best logo,
   typography vibe). Audit-logged as `llm_calls` + `audit_events`.
4. **Contrast check** — every token in the candidate kit evaluated
   against the surfaces it'll touch (primary on white, white on
   primary, accent on surface, text on surface, etc.). Produces a
   per-token `contrast_report` with WCAG-AA ratios. Failing tokens get
   one or more hue-preserving suggested substitutes.
5. **Analyst confirmation** in the wizard. Failing tokens must be
   resolved (suggested or custom hex, both re-checked) before the kit
   can save. Every per-token decision is recorded as `brand.token_chosen`.

Step 3 falls back gracefully: if the vision call fails or rate-limits,
the wizard advances to Step 5 with the scraped candidates as-is.

### Layer 3 — Theme delivery

- Tailwind config refactored once from static HSL values to CSS-variable
  references (the standard shadcn pattern). shadcn primitives need no
  changes — they already reference token names by convention.
- FastAPI exposes `GET /api/brand/active` and `GET /api/brand/preview/{id}`;
  the response includes an inline CSS-variable block string so the
  React `ThemeProvider` injects it directly into `:root` without
  client-side recomputation.
- Fonts loaded via `<link>` (Google Fonts) or `<style>@font-face` (asset
  fonts). System fonts need no load.
- Admin preview route uses an alternate `BrandPreviewProvider` that
  applies variables to a scoped wrapper, so the surrounding admin chrome
  doesn't get reskinned mid-preview.

---

## Setup wizard UX

Four steps. Routes live under `/admin/brand`. Same flow runs for first
install and for re-extraction.

1. **URL** — institution's main website. Optional brand-guidelines URL
   (PDF or page) as a second source for color names.
2. **Extract** — progress stream showing each pipeline step (rendered,
   scraped, vision-called). The user sees what's audit-logged.
3. **Confirm tokens** — every token shown with candidate chips. Active
   selection is highlighted. Failing tokens get an `AA fail` stamp with
   the contrast ratio and **must** be replaced before continuing. A
   "custom hex" affordance is itself contrast-checked on entry. Every
   choice writes `brand.token_chosen` with original + substituted hex.
4. **Live preview + confirm** — the real IRB Explorer rendered with the
   draft kit (not a mockup; uses the preview API). Confirm flips
   `active_version_id` atomically; `["brand", "active"]` query is
   invalidated and the chrome re-themes without reload.

---

## Backend schema + API

### New SQLAlchemy models (one alembic migration)

```
institution_brand                # singleton row, id = 1
  id                int  PK
  active_version_id int  FK -> brand_kit_versions.id  (nullable until first setup)
  created_at        datetime
  updated_at        datetime

brand_kit_versions               # immutable, append-only
  id                    int  PK
  source_url            text                # the URL the analyst entered
  source_guidelines_url text  nullable      # optional PDF/page
  extracted_at          datetime
  extracted_by          text                # analyst id (forward-compat for auth)
  raw_kit               json                # pre-substitution extractor output
  applied_kit           json                # analyst-confirmed, AA-validated
  contrast_report       json                # per-token pass/fail + ratios
  llm_call_id           int  FK -> llm_calls.id  nullable
  confirmed_at          datetime  nullable  # null until Step 4 confirm
  confirmed_by          text     nullable

brand_assets                     # logos + font files, content-addressed
  id              int  PK
  version_id      int  FK -> brand_kit_versions.id
  kind            varchar(16)           # "logo" | "favicon" | "font_woff2"
  sha256          char(64)              # also the filename in STORAGE_DIR/brand/
  mime_type       varchar(64)
  byte_size       int
  metadata        json                  # width/height for logos; family/weight for fonts
```

### Pydantic kit model (`src/branding/models.py`)

```python
class BrandKit(BaseModel):
    primary: HexColor                   # CTAs, headings
    secondary: HexColor                 # surfaces, chrome
    accent: HexColor                    # highlights, pills
    surface: HexColor                   # page background
    surface_alt: HexColor               # cards, panels
    text: HexColor                      # body text
    text_muted: HexColor                # secondary text
    heading_font: FontRef               # {family, source: "google"|"system"|"asset", weight}
    body_font: FontRef
    radius_px: Literal[4, 6, 10]        # compact | standard | airy
    logo_asset_id: int | None
    favicon_asset_id: int | None
    light_dark_intent: Literal["light", "dark", "auto"]
```

### API endpoints (JSON-only, per `CLAUDE.md`)

```
GET   /api/brand/active                       -> BrandKitResponse (or 404 if not set up)
GET   /api/brand/preview/{version_id}         -> BrandKitResponse  (admin-only)
GET   /api/brand/assets/{sha256}              -> binary asset; long Cache-Control
POST  /api/admin/brand/extract                -> { version_id } (background task)
GET   /api/admin/brand/extract/{version_id}   -> { status, raw_kit, contrast_report, candidates }
POST  /api/admin/brand/version/{version_id}/confirm
        body: { applied_kit, per_token_decisions }
        -> { active_version_id }              # atomic UPDATE on institution_brand
GET   /api/admin/brand/versions               -> list (for rollback UI)
POST  /api/admin/brand/rollback/{version_id}  -> { active_version_id }
```

`BrandKitResponse` includes the kit JSON **plus** an inline CSS variable
block string the `ThemeProvider` injects directly — saves a render-time
computation in the browser.

### Integration with existing patterns

- **LLM gateway:** vision call uses a new `client.call_vision()` method
  on `src/llm/client.py`. Same audit + storage discipline as
  text calls. Prompt versioned at `src/llm/prompts/brand_extract.py`
  with `PROMPT_VERSION = "brand_extract@v1"`.
- **Audit events:** new namespaced types — `brand.extract_started`,
  `brand.extract_completed`, `brand.token_chosen`, `brand.kit_confirmed`,
  `brand.kit_rolled_back`, `brand.drift_detected`.
- **Pipeline:** extraction runs as a FastAPI `BackgroundTask` (same
  pattern as `parse_and_deidentify` in `src/pipeline.py`). New helper
  `src/branding/pipeline.py: extract_and_score(url, guidelines_url) -> int`
  returns the version_id.
- **New deps:** Playwright (headless render + screenshot) and a small
  WCAG contrast lib (`wcag-contrast-ratio`). Vision uses the existing
  Anthropic client.

### Files to add

- `src/branding/models.py` — Pydantic models
- `src/branding/extractor.py` — Playwright + DOM scraping + screenshot sampling
- `src/branding/contrast.py` — WCAG-AA math + hue-preserving substitute generator
- `src/branding/pipeline.py` — orchestration (render → scrape → vision → contrast)
- `src/web/routes/brand.py` — endpoints listed above
- `src/llm/prompts/brand_extract.py` — versioned vision prompt
- `src/db/models.py` — three new SQLAlchemy models (added to the existing file)
- One alembic migration

### Files to touch

- `src/llm/client.py` — add `call_vision()` method
- `src/web/app.py` — mount the new router; mount `/api/brand/assets/`
  static-via-DB-lookup route

---

## Frontend theme machinery

### Tailwind refactor

`frontend/tailwind.config.ts` migrates from static HSL values to
CSS-variable references:

```ts
colors: {
  primary:    "hsl(var(--primary))",
  secondary:  "hsl(var(--secondary))",
  accent:     "hsl(var(--accent))",
  background: "hsl(var(--background))",
  foreground: "hsl(var(--foreground))",
  // ...
}
```

Defaults move into `frontend/src/index.css` under `:root { --primary: 222 47% 11%; … }`
so the app still renders if the brand API returns 404.

### `<ThemeProvider>` component

Mounted once in `frontend/src/App.tsx`, wrapping the existing
`QueryClientProvider` children. Fetches `/api/brand/active` with
`staleTime: Infinity` (brand changes are explicit events, not polled),
applies the CSS variables to `document.documentElement`, loads fonts
idempotently (checks for an existing `<link data-brand-font="...">` tag
before appending), and exposes a `useBrand()` context for components
that need the logo URL or org name.

### Preview swap mechanic

The admin preview route uses `<BrandPreviewProvider versionId={id}>`,
which calls `/api/brand/preview/{id}` instead of `/api/brand/active`
and applies variables to a scoped `<div className="brand-preview-root">`
wrapper. On Confirm, the frontend calls
`POST /api/admin/brand/version/{id}/confirm`, invalidates the
`["brand", "active"]` query, and the main provider re-fetches — UI
flips atomically with no reload.

### Files to add

- `frontend/src/components/ThemeProvider.tsx`
- `frontend/src/components/BrandLogo.tsx`
- `frontend/src/lib/applyKit.ts` — pure `applyKitToRoot`, `loadFonts`
- `frontend/src/pages/admin/BrandSetupPage.tsx` — the four-step wizard
- `frontend/src/pages/admin/BrandPreviewPage.tsx`

### Files to touch

- `frontend/tailwind.config.ts` — token names → CSS variable refs
- `frontend/src/index.css` — add `:root` defaults
- `frontend/src/App.tsx` — mount `<ThemeProvider>`; add admin routes
- `frontend/src/components/StageStepper.tsx` — hardcoded org text →
  `<OrgName />` / `<BrandLogo />`

---

## Refresh policy

1. **Manual re-extract** (default): analyst opens `/admin/brand`,
   source URL is pre-filled, the four-step wizard runs.
2. **Quiet drift check** (optional): `make verify-brand-current`
   re-runs extraction without applying, diffs against the active kit,
   writes the diff to `audit_events` as `brand.drift_detected`.
   Informational only, **never failing** — mirrors the existing
   `make verify-corpus-current` posture.
3. **Scheduled refresh**: explicitly out of scope. Brand changes are
   too consequential to apply without an analyst's eyes on Step 4
   preview.

Rollback: `POST /api/admin/brand/rollback/{version_id}` flips
`active_version_id` to any prior version row; recorded as
`brand.kit_rolled_back`.

---

## Open dependencies (`# OPEN:` markers)

- **OPEN-B1 — Auth/RBAC.** The codebase has no auth yet (single
  analyst per deploy assumption). The wizard is "admin-only" in name;
  until auth lands, it's gated by an env flag
  `BRAND_ADMIN_ENABLED=true` and route obscurity. Marker in
  `src/web/routes/brand.py`.
- **OPEN-B2 — Brand-guidelines PDF parsing.** The Step 1 optional
  brand-guidelines URL is wired but PDF extraction defers to the
  existing parsing infra; we may want a dedicated SOP-style prompt for
  it later. Marker in `src/branding/extractor.py`.
- **OPEN-B3 — Non-Latin typography.** Google Fonts handles most
  institutional choices, but Asian/RTL-language institutional sites may
  need self-hosted fonts the system doesn't yet vet. Marker in
  `src/branding/extractor.py`.

---

## Explicit scope cuts (YAGNI)

- **Motion language extraction.** Tier-D mentioned it; can't reliably
  derive motion intent from a static page render. Default Tailwind
  transitions stay.
- **Runtime dark mode toggle.** `light_dark_intent` is captured and
  applied at extraction time, but no end-user toggle.
- **Multiple concurrent brand kits.** Singleton enforces "one active
  kit." Multi-tenancy was ruled out earlier.
- **Brand-guideline policy enforcement** (e.g., "only use shield on
  white surfaces"). Analyst eyes Step 4 preview instead.
- **Custom CSS injection.** Refuses to scale, ends up unreviewable. Out.

---

## Verification

End-to-end test plan, runnable once the implementation lands:

1. **Pytest fixtures** (`tests/branding/fixtures/`): three captured
   HTML pages — a serif university site, a sans-serif hospital site, a
   JS-heavy SPA. Extractor runs against each; snapshot the candidate
   kit; assert AA pass/fail counts match expected.
2. **WCAG math unit tests** in `tests/branding/test_contrast.py`:
   known-good pairs from the WCAG spec table; verify
   hue-preserving-substitute generator never returns a failing color.
3. **LLM gateway test:** mock the vision call to return a fixed
   `BrandKitCandidates` JSON; assert `llm_calls` + `audit_events` rows
   are written; assert prompt id + version recorded.
4. **End-to-end:** Playwright test (re-uses the headless install) drives
   `/admin/brand` against a fixture URL served locally, walks the
   wizard, asserts the post-confirm `:root` CSS variables match the
   chosen kit.
5. **Manual sanity:** run `make dev` + `cd frontend && npm run dev`,
   point the wizard at three real institutional URLs (e.g. harvard.edu,
   mayoclinic.org, mit.edu), confirm the wizard produces visually
   coherent kits and Stage 4 panels look "of" each institution.

---

## Phase placement

This sits naturally alongside **R2 (intake/study workspace polish)** as
a parallel non-blocking workstream. It does not touch the regulatory
corpus, LLM prompts for jurisdictional/triage gates, or the
determination engine. It can land before, during, or after R3 without
sequencing risk.
