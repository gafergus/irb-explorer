# Adaptive Institution Branding — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the IRB Explorer frontend adaptive to an institution's branding — given the institution's website URL, extract a complete WCAG-AA-validated theme (colors, typography, logo, radius), let an analyst confirm it in a four-step wizard, and apply it across the app via CSS variables.

**Architecture:** Single-tenant. Hybrid extraction pipeline (Playwright headless render → DOM/CSS scraper → Claude vision call via existing LLM gateway → contrast check). Versioned, append-only `brand_kit_versions` with a singleton pointer for rollback. Frontend `<ThemeProvider>` injects CSS variables into `:root`; admin preview uses a scoped wrapper.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, alembic, Pydantic v2, Playwright (new), `wcag-contrast-ratio` (new). React 18, Tailwind, shadcn/ui, TanStack Query.

**Spec:** [docs/superpowers/specs/2026-05-24-adaptive-institution-branding-design.md](../specs/2026-05-24-adaptive-institution-branding-design.md)

---

## File map

**New backend files:**
- `src/branding/__init__.py`
- `src/branding/models.py` — Pydantic kit/asset models
- `src/branding/contrast.py` — WCAG-AA math + hue-preserving substitute generator
- `src/branding/scraper.py` — DOM/CSS/manifest scraping (pure, fixture-testable)
- `src/branding/palette.py` — screenshot k-means color sampling
- `src/branding/extractor.py` — Playwright render orchestration
- `src/branding/pipeline.py` — end-to-end orchestration (render → scrape → vision → contrast)
- `src/branding/assets.py` — content-addressed asset writer
- `src/llm/prompts/brand_extract.py` — vision prompt, versioned
- `src/web/brand_routes.py` — new APIRouter for brand endpoints
- `alembic/versions/0009_branding.py` — three new tables

**New backend tests:**
- `tests/branding/__init__.py`
- `tests/branding/fixtures/serif_university.html`
- `tests/branding/fixtures/sans_hospital.html`
- `tests/branding/fixtures/spa_simple.html`
- `tests/branding/test_contrast.py`
- `tests/branding/test_scraper.py`
- `tests/branding/test_assets.py`
- `tests/branding/test_pipeline.py`
- `tests/branding/test_brand_routes.py`

**Modified backend files:**
- `src/db/models.py` — add `InstitutionBrand`, `BrandKitVersion`, `BrandAsset`
- `src/llm/client.py` — add `call_vision()` method
- `src/web/routes.py` OR `src/web/app.py` — mount `brand_routes.router`
- `pyproject.toml` — add `playwright`, `wcag-contrast-ratio`, `Pillow`, `scikit-learn` (for k-means)
- `Makefile` — add `verify-brand-current` target
- `.gitignore` — add `.superpowers/`

**New frontend files:**
- `frontend/src/components/ThemeProvider.tsx`
- `frontend/src/components/BrandLogo.tsx`
- `frontend/src/components/OrgName.tsx`
- `frontend/src/lib/applyKit.ts`
- `frontend/src/lib/contrast.ts` — small client-side helper for "custom hex" re-check
- `frontend/src/hooks/useBrand.ts`
- `frontend/src/hooks/useBrandExtract.ts`
- `frontend/src/pages/admin/BrandSetupPage.tsx`
- `frontend/src/pages/admin/BrandPreviewPage.tsx`

**Modified frontend files:**
- `frontend/tailwind.config.ts` — token names → CSS variable refs
- `frontend/src/index.css` — `:root` default variable block
- `frontend/src/App.tsx` — mount `<ThemeProvider>`; add admin routes
- `frontend/src/components/StageStepper.tsx` — hardcoded org text → `<OrgName />` + `<BrandLogo />`

---

## Pre-flight

### Task 0: Repo hygiene

**Files:**
- Modify: `.gitignore`

- [ ] **Step 1: Add `.superpowers/` to `.gitignore`**

Append the following line to `.gitignore` (visual-companion mockups persist there during brainstorming and shouldn't be tracked):

```
.superpowers/
```

- [ ] **Step 2: Commit**

```bash
git add .gitignore
git commit -m "chore: gitignore .superpowers/ brainstorm artifacts"
```

---

## Phase 1 — Theme infrastructure

Goal at end of Phase 1: the app renders identically to today, but every color comes from a CSS variable. A hand-written kit JSON inserted directly into the DB produces a themed UI. No extraction yet, no wizard yet.

### Task 1: Tailwind refactor + CSS variable defaults

**Files:**
- Modify: `frontend/tailwind.config.ts`
- Modify: `frontend/src/index.css`

- [ ] **Step 1: Refactor `frontend/tailwind.config.ts` to use CSS variables**

Replace the entire `colors` block in the existing config. The full new file:

```ts
import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        border: "hsl(var(--border))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        muted: "hsl(var(--muted))",
        "muted-foreground": "hsl(var(--muted-foreground))",
        primary: "hsl(var(--primary))",
        "primary-foreground": "hsl(var(--primary-foreground))",
        secondary: "hsl(var(--secondary))",
        "secondary-foreground": "hsl(var(--secondary-foreground))",
        accent: "hsl(var(--accent))",
        "accent-foreground": "hsl(var(--accent-foreground))",
        destructive: "hsl(var(--destructive))",
        "destructive-foreground": "hsl(var(--destructive-foreground))",
        surface: "hsl(var(--surface))",
        "surface-alt": "hsl(var(--surface-alt))",
      },
      borderRadius: {
        DEFAULT: "var(--radius)",
      },
      fontFamily: {
        sans: ["var(--font-body)", "ui-sans-serif", "-apple-system", "BlinkMacSystemFont", "Inter", "sans-serif"],
        heading: ["var(--font-heading)", "var(--font-body)", "ui-sans-serif", "sans-serif"],
      },
    },
  },
  plugins: [],
} satisfies Config;
```

- [ ] **Step 2: Add `:root` defaults to `frontend/src/index.css`**

Replace the file with:

```css
@tailwind base;
@tailwind components;
@tailwind utilities;

:root {
  --background: 0 0% 100%;
  --foreground: 222 47% 11%;
  --border: 220 13% 91%;
  --muted: 210 40% 96%;
  --muted-foreground: 215 16% 47%;
  --primary: 222 47% 11%;
  --primary-foreground: 0 0% 100%;
  --secondary: 210 40% 96%;
  --secondary-foreground: 222 47% 11%;
  --accent: 210 40% 96%;
  --accent-foreground: 222 47% 11%;
  --destructive: 0 84% 60%;
  --destructive-foreground: 0 0% 100%;
  --surface: 0 0% 100%;
  --surface-alt: 210 40% 98%;
  --radius: 6px;
  --font-body: "Inter";
  --font-heading: "Inter";

  font-family: var(--font-body), ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
  color: hsl(var(--foreground));
  background-color: hsl(var(--background));
}

body { margin: 0; min-height: 100vh; }
```

- [ ] **Step 3: Verify the app still renders unchanged**

```bash
cd frontend && npm run dev
```
Open `http://localhost:5173`. Confirm Dashboard, StudyPage, etc. look identical to before the refactor. No regressions.

- [ ] **Step 4: Verify typecheck passes**

```bash
cd frontend && npm run typecheck
```
Expected: PASS (no type errors).

- [ ] **Step 5: Commit**

```bash
git add frontend/tailwind.config.ts frontend/src/index.css
git commit -m "refactor(frontend): tailwind tokens move to CSS variables

No visible change. Sets up runtime theming via :root variable overrides."
```

---

### Task 2: Branding DB models + migration

**Files:**
- Modify: `src/db/models.py`
- Create: `alembic/versions/0009_branding.py`
- Create: `tests/branding/__init__.py` (empty)
- Create: `tests/branding/test_models.py`

- [ ] **Step 1: Write the failing test**

Create `tests/branding/test_models.py`:

```python
from db.models import InstitutionBrand, BrandKitVersion, BrandAsset
from db.session import SessionLocal


def test_brand_tables_present():
    """Migration 0009 must create the three branding tables."""
    with SessionLocal() as s:
        assert s.query(InstitutionBrand).count() == 0
        assert s.query(BrandKitVersion).count() == 0
        assert s.query(BrandAsset).count() == 0


def test_can_insert_minimal_version_and_pointer():
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            raw_kit={"primary": "#000000"},
            applied_kit={"primary": "#000000"},
            contrast_report={},
        )
        s.add(v)
        s.flush()
        brand = InstitutionBrand(id=1, active_version_id=v.id)
        s.add(brand)
        s.commit()
        assert brand.active_version_id == v.id
```

- [ ] **Step 2: Run test to verify it fails**

```bash
make test ARGS='tests/branding/test_models.py -v'
```
Expected: FAIL with `ImportError: cannot import name 'InstitutionBrand' from 'db.models'`.

- [ ] **Step 3: Add the three SQLAlchemy models**

Append to `src/db/models.py` (after the existing model definitions; reuse the existing `Base`, `JSON`, `ForeignKey`, `Integer`, `String`, `DateTime` imports already at top of file):

```python
class InstitutionBrand(Base):
    __tablename__ = "institution_brand"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    active_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("brand_kit_versions.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class BrandKitVersion(Base):
    __tablename__ = "brand_kit_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_guidelines_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    extracted_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_kit: Mapped[dict] = mapped_column(JSON, nullable=False)
    applied_kit: Mapped[dict] = mapped_column(JSON, nullable=False)
    contrast_report: Mapped[dict] = mapped_column(JSON, nullable=False)
    llm_call_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("llm_calls.id"), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)

    assets: Mapped[list["BrandAsset"]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )


class BrandAsset(Base):
    __tablename__ = "brand_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("brand_kit_versions.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # "logo"|"favicon"|"font_woff2"
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)

    version: Mapped["BrandKitVersion"] = relationship(back_populates="assets")
```

Note: column attribute is `metadata_json` because `metadata` is reserved on `DeclarativeBase`; the SQL column is still named `metadata`.

- [ ] **Step 4: Write the alembic migration**

Create `alembic/versions/0009_branding.py`:

```python
"""branding tables

Revision ID: 0009
Revises: 0008
Create Date: 2026-05-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brand_kit_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("source_guidelines_url", sa.Text(), nullable=True),
        sa.Column("extracted_at", sa.DateTime(), nullable=False),
        sa.Column("extracted_by", sa.String(128), nullable=True),
        sa.Column("raw_kit", sa.JSON(), nullable=False),
        sa.Column("applied_kit", sa.JSON(), nullable=False),
        sa.Column("contrast_report", sa.JSON(), nullable=False),
        sa.Column("llm_call_id", sa.String(36), sa.ForeignKey("llm_calls.id"), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("confirmed_by", sa.String(128), nullable=True),
    )
    op.create_table(
        "institution_brand",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("active_version_id", sa.Integer(), sa.ForeignKey("brand_kit_versions.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "brand_assets",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("version_id", sa.Integer(), sa.ForeignKey("brand_kit_versions.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("mime_type", sa.String(64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("brand_assets")
    op.drop_table("institution_brand")
    op.drop_table("brand_kit_versions")
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
make test ARGS='tests/branding/test_models.py -v'
```
Expected: PASS (both tests). The `isolated_database` autouse fixture in `tests/conftest.py` applies migrations against a fresh SQLite, so the new tables exist.

- [ ] **Step 6: Commit**

```bash
git add src/db/models.py alembic/versions/0009_branding.py tests/branding/__init__.py tests/branding/test_models.py
git commit -m "feat(db): branding tables — institution_brand, brand_kit_versions, brand_assets

Singleton + append-only versions for rollback. Asset table is content-addressed
by sha256, mirroring STORAGE_DIR/llm/ layout."
```

---

### Task 3: Pydantic kit models

**Files:**
- Create: `src/branding/__init__.py` (empty)
- Create: `src/branding/models.py`
- Create: `tests/branding/test_pydantic_models.py`

- [ ] **Step 1: Write the failing test**

Create `tests/branding/test_pydantic_models.py`:

```python
import pytest
from pydantic import ValidationError

from branding.models import BrandKit, FontRef, HexColor


def test_hex_color_accepts_lowercase_and_uppercase():
    BrandKit(
        primary="#a51c30",
        secondary="#1E1E1E",
        accent="#7a5c0d",
        surface="#ffffff",
        surface_alt="#f7f7f7",
        text="#111827",
        text_muted="#6b7280",
        heading_font=FontRef(family="Crimson Text", source="google", weight=700),
        body_font=FontRef(family="Inter", source="google", weight=400),
        radius_px=6,
        logo_asset_id=None,
        favicon_asset_id=None,
        light_dark_intent="light",
    )


def test_hex_color_rejects_garbage():
    with pytest.raises(ValidationError):
        HexColor.validate("not-a-color", None)


def test_radius_only_accepts_4_6_10():
    with pytest.raises(ValidationError):
        BrandKit(
            primary="#000000", secondary="#000000", accent="#000000",
            surface="#ffffff", surface_alt="#ffffff",
            text="#000000", text_muted="#000000",
            heading_font=FontRef(family="X", source="system", weight=400),
            body_font=FontRef(family="X", source="system", weight=400),
            radius_px=8,  # invalid
            logo_asset_id=None, favicon_asset_id=None,
            light_dark_intent="light",
        )
```

- [ ] **Step 2: Run test to verify it fails**

```bash
make test ARGS='tests/branding/test_pydantic_models.py -v'
```
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement the models**

Create `src/branding/__init__.py` (empty file).

Create `src/branding/models.py`:

```python
"""Pydantic models for institution brand kits.

Stored as JSON in brand_kit_versions.raw_kit / applied_kit. The API
serializes BrandKit directly; the React ThemeProvider consumes it
via a sibling BrandKitResponse that also includes an inline CSS variable
block string.
"""
from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field, GetCoreSchemaHandler
from pydantic_core import CoreSchema, core_schema

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class HexColor(str):
    """Six-digit hex color, normalized to lowercase."""

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_after_validator_function(cls.validate, core_schema.str_schema())

    @classmethod
    def validate(cls, value: str, _info=None) -> "HexColor":
        if not isinstance(value, str) or not _HEX_RE.match(value):
            raise ValueError(f"invalid hex color: {value!r}")
        return cls(value.lower())


class FontRef(BaseModel):
    family: str
    source: Literal["google", "system", "asset"]
    weight: int = Field(ge=100, le=900)
    asset_id: int | None = None  # required when source == "asset"


class BrandKit(BaseModel):
    primary: HexColor
    secondary: HexColor
    accent: HexColor
    surface: HexColor
    surface_alt: HexColor
    text: HexColor
    text_muted: HexColor
    heading_font: FontRef
    body_font: FontRef
    radius_px: Literal[4, 6, 10]
    logo_asset_id: int | None
    favicon_asset_id: int | None
    light_dark_intent: Literal["light", "dark", "auto"]


class BrandKitCandidates(BaseModel):
    """Vision LLM response shape."""

    primary_candidates: list[HexColor] = Field(min_length=1, max_length=5)
    secondary_candidates: list[HexColor] = Field(min_length=1, max_length=5)
    accent_candidates: list[HexColor] = Field(min_length=1, max_length=5)
    heading_font_candidates: list[FontRef] = Field(min_length=1, max_length=4)
    body_font_candidates: list[FontRef] = Field(min_length=1, max_length=4)
    light_dark_intent: Literal["light", "dark", "auto"]
    radius_px: Literal[4, 6, 10]
    rationale: str  # short explanation, audit-only
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
make test ARGS='tests/branding/test_pydantic_models.py -v'
```
Expected: PASS (all three tests).

- [ ] **Step 5: Commit**

```bash
git add src/branding/__init__.py src/branding/models.py tests/branding/test_pydantic_models.py
git commit -m "feat(branding): Pydantic models — BrandKit, FontRef, HexColor, BrandKitCandidates"
```

---

### Task 4: GET /api/brand/active endpoint + asset serving stub

**Files:**
- Create: `src/web/brand_routes.py`
- Modify: `src/web/routes.py` (or `src/web/app.py` — the file that creates the FastAPI app)
- Create: `tests/branding/test_brand_routes.py`

- [ ] **Step 1: Confirm where the FastAPI `app` is built and exported**

```bash
grep -rn "FastAPI(" src/web/
grep -rn "^app = \|^from .* import app" src/web/ src/__init__.py 2>/dev/null
```
The output identifies the module path you import `app` from. **Substitute that path into every `from web.app import app` line in this plan** (Tasks 4, 10, 11, 15) before running the tests. If the path is, say, `from web.routes import app`, do a find-and-replace on the test files as you create them.

- [ ] **Step 2: Write the failing test**

Create `tests/branding/test_brand_routes.py`:

```python
from datetime import datetime

from fastapi.testclient import TestClient

from db.models import BrandKitVersion, InstitutionBrand
from db.session import SessionLocal
from web.app import app  # adjust import per Step 1 finding


def test_active_brand_404_when_not_set_up():
    client = TestClient(app)
    response = client.get("/api/brand/active")
    assert response.status_code == 404


def test_active_brand_returns_kit_when_pointer_set():
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            extracted_at=datetime.utcnow(),
            raw_kit={"primary": "#000000"},
            applied_kit={
                "primary": "#a51c30", "secondary": "#1e1e1e", "accent": "#7a5c0d",
                "surface": "#ffffff", "surface_alt": "#f7f7f7",
                "text": "#111827", "text_muted": "#6b7280",
                "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
                "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
                "radius_px": 6,
                "logo_asset_id": None, "favicon_asset_id": None,
                "light_dark_intent": "light",
            },
            contrast_report={"all_pass": True},
            confirmed_at=datetime.utcnow(),
        )
        s.add(v)
        s.flush()
        s.add(InstitutionBrand(id=1, active_version_id=v.id))
        s.commit()

    client = TestClient(app)
    response = client.get("/api/brand/active")
    assert response.status_code == 200
    body = response.json()
    assert body["kit"]["primary"] == "#a51c30"
    assert "--primary:" in body["css_variables"]
    assert body["logo_url"] is None  # no asset attached in this fixture
```

- [ ] **Step 3: Run test to verify it fails**

```bash
make test ARGS='tests/branding/test_brand_routes.py -v'
```
Expected: FAIL (both — route doesn't exist; first returns 404 by FastAPI default if app reachable, second can't pass).

- [ ] **Step 4: Implement the route and a small CSS-variable serializer**

Create `src/branding/css.py`:

```python
"""Render a BrandKit to a `:root { --token: H S% L%; ... }` CSS block."""
from __future__ import annotations

import colorsys

from .models import BrandKit


def _hex_to_hsl_tuple(hex_str: str) -> tuple[float, float, float]:
    h = hex_str.lstrip("#")
    r, g, b = int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255
    hue, lit, sat = colorsys.rgb_to_hls(r, g, b)
    return hue * 360, sat * 100, lit * 100


def _hsl_str(hex_str: str) -> str:
    hue, sat, lit = _hex_to_hsl_tuple(hex_str)
    return f"{hue:.0f} {sat:.0f}% {lit:.0f}%"


def render_css_variables(kit: BrandKit) -> str:
    lines = [
        f"--primary: {_hsl_str(kit.primary)};",
        f"--primary-foreground: {_hsl_str(kit.surface)};",
        f"--secondary: {_hsl_str(kit.secondary)};",
        f"--secondary-foreground: {_hsl_str(kit.surface)};",
        f"--accent: {_hsl_str(kit.accent)};",
        f"--accent-foreground: {_hsl_str(kit.surface)};",
        f"--background: {_hsl_str(kit.surface)};",
        f"--foreground: {_hsl_str(kit.text)};",
        f"--muted: {_hsl_str(kit.surface_alt)};",
        f"--muted-foreground: {_hsl_str(kit.text_muted)};",
        f"--surface: {_hsl_str(kit.surface)};",
        f"--surface-alt: {_hsl_str(kit.surface_alt)};",
        f"--radius: {kit.radius_px}px;",
        f"--font-body: \"{kit.body_font.family}\";",
        f"--font-heading: \"{kit.heading_font.family}\";",
    ]
    return ":root {\n  " + "\n  ".join(lines) + "\n}"
```

Create `src/web/brand_routes.py`:

```python
"""HTTP routes for institution branding (read-only + admin)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from branding.css import render_css_variables
from branding.models import BrandKit
from db.models import InstitutionBrand
from db.session import SessionLocal

router = APIRouter()


@router.get("/api/brand/active")
def get_active_brand() -> dict:
    with SessionLocal() as s:
        brand = s.get(InstitutionBrand, 1)
        if brand is None or brand.active_version_id is None:
            raise HTTPException(status_code=404, detail="no active brand kit")
        version = brand.active_version  # via relationship — add to model in Step 5
        kit = BrandKit.model_validate(version.applied_kit)
        logo_url = _resolve_asset_url(s, kit.logo_asset_id)
        favicon_url = _resolve_asset_url(s, kit.favicon_asset_id)
        return {
            "kit": kit.model_dump(mode="json"),
            "css_variables": render_css_variables(kit),
            "version_id": version.id,
            "source_url": version.source_url,
            "logo_url": logo_url,
            "favicon_url": favicon_url,
        }


def _resolve_asset_url(session, asset_id: int | None) -> str | None:
    """Convert a brand_assets.id to the public /api/brand/assets/{sha256} URL."""
    if asset_id is None:
        return None
    from db.models import BrandAsset
    asset = session.get(BrandAsset, asset_id)
    if asset is None:
        return None
    return f"/api/brand/assets/{asset.sha256}"
```

- [ ] **Step 5: Add the `active_version` relationship on `InstitutionBrand`**

In `src/db/models.py`, add to `InstitutionBrand`:

```python
    active_version: Mapped["BrandKitVersion | None"] = relationship(
        "BrandKitVersion", foreign_keys=[active_version_id]
    )
```

- [ ] **Step 6: Mount the router**

In whichever file holds the `FastAPI()` constructor (per Step 1), add:

```python
from web.brand_routes import router as brand_router

app.include_router(brand_router)
```

- [ ] **Step 7: Run tests**

```bash
make test ARGS='tests/branding/test_brand_routes.py -v'
```
Expected: PASS (both tests).

- [ ] **Step 8: Commit**

```bash
git add src/branding/css.py src/web/brand_routes.py src/db/models.py src/web/*.py tests/branding/test_brand_routes.py
git commit -m "feat(api): GET /api/brand/active returns kit + CSS variable block

Returns 404 until a brand kit is set up. CSS variables rendered in HSL
component form for Tailwind compatibility."
```

---

### Task 5: ThemeProvider + BrandLogo + wire into App

**Files:**
- Create: `frontend/src/lib/applyKit.ts`
- Create: `frontend/src/hooks/useBrand.ts`
- Create: `frontend/src/components/ThemeProvider.tsx`
- Create: `frontend/src/components/BrandLogo.tsx`
- Create: `frontend/src/components/OrgName.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/components/StageStepper.tsx`
- Modify: `frontend/src/api/client.ts` (add fetchBrandActive)

- [ ] **Step 1: Add the API fetch function**

Open `frontend/src/api/client.ts` and add:

```ts
export type BrandKit = {
  primary: string; secondary: string; accent: string;
  surface: string; surface_alt: string; text: string; text_muted: string;
  heading_font: { family: string; source: "google" | "system" | "asset"; weight: number; asset_id: number | null };
  body_font:    { family: string; source: "google" | "system" | "asset"; weight: number; asset_id: number | null };
  radius_px: 4 | 6 | 10;
  logo_asset_id: number | null;
  favicon_asset_id: number | null;
  light_dark_intent: "light" | "dark" | "auto";
};

export type BrandResponse = {
  kit: BrandKit;
  css_variables: string;
  version_id: number;
  source_url: string;
  logo_url: string | null;       // resolved /api/brand/assets/{sha256} or null
  favicon_url: string | null;
};

export async function fetchBrandActive(): Promise<BrandResponse | null> {
  const r = await fetch("/api/brand/active");
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`brand fetch failed: ${r.status}`);
  return r.json();
}
```

- [ ] **Step 2: Implement `applyKit` utilities**

Create `frontend/src/lib/applyKit.ts`:

```ts
import type { BrandResponse } from "@/api/client";

const FONT_LINK_ATTR = "data-brand-font";

export function applyKitToRoot(brand: BrandResponse) {
  let style = document.getElementById("brand-vars") as HTMLStyleElement | null;
  if (!style) {
    style = document.createElement("style");
    style.id = "brand-vars";
    document.head.appendChild(style);
  }
  style.textContent = brand.css_variables;
}

export function loadFonts(brand: BrandResponse) {
  const families = [brand.kit.heading_font, brand.kit.body_font].filter(
    (f) => f.source === "google",
  );
  // Remove stale brand-font links not in the current set.
  document.querySelectorAll(`link[${FONT_LINK_ATTR}]`).forEach((el) => {
    const family = el.getAttribute(FONT_LINK_ATTR);
    if (!families.some((f) => f.family === family)) el.remove();
  });
  for (const f of families) {
    if (document.querySelector(`link[${FONT_LINK_ATTR}="${f.family}"]`)) continue;
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.setAttribute(FONT_LINK_ATTR, f.family);
    link.href = `https://fonts.googleapis.com/css2?family=${encodeURIComponent(f.family)}:wght@${f.weight}&display=swap`;
    document.head.appendChild(link);
  }
}
```

- [ ] **Step 3: Implement the context + hook**

Create `frontend/src/hooks/useBrand.ts`:

```ts
import { createContext, useContext } from "react";
import type { BrandResponse } from "@/api/client";

export const BrandContext = createContext<BrandResponse | null>(null);

export function useBrand(): BrandResponse | null {
  return useContext(BrandContext);
}
```

- [ ] **Step 4: Implement `ThemeProvider`**

Create `frontend/src/components/ThemeProvider.tsx`:

```tsx
import { useEffect, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchBrandActive } from "@/api/client";
import { applyKitToRoot, loadFonts } from "@/lib/applyKit";
import { BrandContext } from "@/hooks/useBrand";

export function ThemeProvider({ children }: { children: ReactNode }) {
  const { data } = useQuery({
    queryKey: ["brand", "active"],
    queryFn: fetchBrandActive,
    staleTime: Infinity,
    retry: false,
  });

  useEffect(() => {
    if (!data) return;
    applyKitToRoot(data);
    loadFonts(data);
  }, [data]);

  return <BrandContext.Provider value={data ?? null}>{children}</BrandContext.Provider>;
}
```

- [ ] **Step 5: Implement `BrandLogo` and `OrgName`**

Create `frontend/src/components/BrandLogo.tsx`:

```tsx
import { useBrand } from "@/hooks/useBrand";

export function BrandLogo({ className = "h-6" }: { className?: string }) {
  const brand = useBrand();
  if (!brand?.logo_url) {
    return <span className={`font-semibold ${className}`}>IRB Explorer</span>;
  }
  return (
    <img
      src={brand.logo_url}
      alt="Institution logo"
      className={className}
    />
  );
}
```

Create `frontend/src/components/OrgName.tsx`:

```tsx
import { useBrand } from "@/hooks/useBrand";

export function OrgName() {
  const brand = useBrand();
  return <span>{brand?.source_url ? new URL(brand.source_url).hostname : "IRB Explorer"}</span>;
}
```

- [ ] **Step 6: Mount `<ThemeProvider>` in `App.tsx`**

Open `frontend/src/App.tsx` and wrap the existing tree:

```tsx
import { ThemeProvider } from "@/components/ThemeProvider";
// ... existing imports

// Inside the JSX tree, wrap the existing top-level element:
<QueryClientProvider client={queryClient}>
  <ThemeProvider>
    {/* existing children */}
  </ThemeProvider>
</QueryClientProvider>
```

- [ ] **Step 7: Replace hardcoded org text in `StageStepper.tsx`**

Read the existing `frontend/src/components/StageStepper.tsx` and replace any literal "IRB Explorer" string in the header area with `<OrgName />` (import it from `@/components/OrgName`). If the file has no header, skip this step.

- [ ] **Step 8: Manual verification in browser**

```bash
cd frontend && npm run dev
```
In another terminal:
```bash
make dev
```
Open `http://localhost:5173`:
- The app should render identically to before (no kit set up → 404 → defaults).
- Open browser devtools → Elements → `<head>`: no `<style id="brand-vars">` should be present yet.
- Browser console: no errors.

Then seed a kit manually (one-shot):
```bash
PYTHONPATH=src .venv/bin/python -c "
from datetime import datetime
from db.models import BrandKitVersion, InstitutionBrand
from db.session import SessionLocal
with SessionLocal() as s:
    v = BrandKitVersion(
        source_url='https://harvard.edu',
        extracted_at=datetime.utcnow(),
        raw_kit={}, contrast_report={},
        applied_kit={
            'primary': '#a51c30', 'secondary': '#1e1e1e', 'accent': '#7a5c0d',
            'surface': '#ffffff', 'surface_alt': '#f7f7f7',
            'text': '#111827', 'text_muted': '#6b7280',
            'heading_font': {'family': 'Crimson Text', 'source': 'google', 'weight': 700, 'asset_id': None},
            'body_font': {'family': 'Inter', 'source': 'google', 'weight': 400, 'asset_id': None},
            'radius_px': 6, 'logo_asset_id': None, 'favicon_asset_id': None,
            'light_dark_intent': 'light',
        },
        confirmed_at=datetime.utcnow(),
    )
    s.add(v); s.flush()
    s.merge(InstitutionBrand(id=1, active_version_id=v.id))
    s.commit()
    print(f'seeded version {v.id}')
"
```
Refresh the browser. Buttons and active-stage indicators should now render in Harvard crimson. Crimson Text serif loaded as the heading font.

- [ ] **Step 9: Commit**

```bash
git add frontend/src/lib/applyKit.ts frontend/src/hooks/useBrand.ts frontend/src/components/ThemeProvider.tsx frontend/src/components/BrandLogo.tsx frontend/src/components/OrgName.tsx frontend/src/App.tsx frontend/src/components/StageStepper.tsx frontend/src/api/client.ts
git commit -m "feat(frontend): ThemeProvider applies CSS variables from /api/brand/active

App renders defaults when no brand is set up; seeded kits flip the chrome
without reload. BrandLogo and OrgName fall back to text + 'IRB Explorer'."
```

**Phase 1 checkpoint:** Themed app works with a hand-seeded kit. No extraction yet. Run the full suite:
```bash
make test
cd frontend && npm run typecheck
```
Both must pass.

---

## Phase 2 — Backend extraction pipeline

Goal at end of Phase 2: `POST /api/admin/brand/extract` with `{url}` runs the full pipeline (Playwright → scrape → vision → contrast) and writes a `brand_kit_versions` row with `confirmed_at = null`. No wizard UI yet — verified via httpx.

### Task 6: Add dependencies + WCAG contrast module

**Files:**
- Modify: `pyproject.toml`
- Create: `src/branding/contrast.py`
- Create: `tests/branding/test_contrast.py`

- [ ] **Step 1: Add dependencies to `pyproject.toml`**

In the `[project]` `dependencies` array, add:

```toml
"playwright>=1.45,<2",
"wcag-contrast-ratio>=0.9,<1",
"Pillow>=10,<12",
"scikit-learn>=1.5,<2",
```

Then install:
```bash
make install
.venv/bin/playwright install chromium
```

- [ ] **Step 2: Write the failing test**

Create `tests/branding/test_contrast.py`:

```python
from branding.contrast import contrast_ratio, suggest_substitute, evaluate_kit_against_surface
from branding.models import BrandKit, FontRef


def test_contrast_ratio_known_values():
    # WCAG spec table: black on white = 21:1
    assert contrast_ratio("#000000", "#ffffff") == 21.0
    # gold on white should fail AA (< 4.5)
    assert contrast_ratio("#d4a017", "#ffffff") < 4.5


def test_suggest_substitute_returns_passing_color_in_same_hue():
    sub = suggest_substitute("#d4a017", background="#ffffff", min_ratio=4.5)
    assert contrast_ratio(sub, "#ffffff") >= 4.5
    # hue is roughly preserved (within 20° in HSL)
    from colorsys import rgb_to_hls
    def hue(h):
        r, g, b = int(h[1:3],16)/255, int(h[3:5],16)/255, int(h[5:7],16)/255
        return rgb_to_hls(r,g,b)[0] * 360
    assert abs(hue(sub) - hue("#d4a017")) < 20


def _kit(primary="#a51c30", accent="#7a5c0d"):
    return BrandKit(
        primary=primary, secondary="#1e1e1e", accent=accent,
        surface="#ffffff", surface_alt="#f7f7f7",
        text="#111827", text_muted="#6b7280",
        heading_font=FontRef(family="Inter", source="google", weight=700),
        body_font=FontRef(family="Inter", source="google", weight=400),
        radius_px=6, logo_asset_id=None, favicon_asset_id=None,
        light_dark_intent="light",
    )


def test_evaluate_kit_flags_failing_tokens():
    kit = _kit(accent="#d4a017")
    report = evaluate_kit_against_surface(kit)
    assert report["all_pass"] is False
    failing = [t["token"] for t in report["tokens"] if not t["passes_aa"]]
    assert "accent_on_surface" in failing


def test_evaluate_kit_all_pass_for_good_kit():
    report = evaluate_kit_against_surface(_kit())
    assert report["all_pass"] is True
```

- [ ] **Step 3: Run test to verify it fails**

```bash
make test ARGS='tests/branding/test_contrast.py -v'
```
Expected: FAIL with `ImportError: cannot import name 'contrast_ratio'`.

- [ ] **Step 4: Implement `contrast.py`**

Create `src/branding/contrast.py`:

```python
"""WCAG-AA contrast math + hue-preserving substitute generator."""
from __future__ import annotations

import colorsys

import wcag_contrast_ratio as wcr

from .models import BrandKit

AA_TEXT = 4.5
AA_UI = 3.0


def _hex_to_rgb01(hex_str: str) -> tuple[float, float, float]:
    h = hex_str.lstrip("#")
    return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255


def _rgb01_to_hex(r: float, g: float, b: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(round(r * 255), round(g * 255), round(b * 255))


def contrast_ratio(foreground: str, background: str) -> float:
    return round(wcr.rgb(_hex_to_rgb01(foreground), _hex_to_rgb01(background)), 1)


def suggest_substitute(
    color: str, *, background: str, min_ratio: float = AA_TEXT
) -> str:
    """Walk the L (lightness) axis in HLS space toward whichever pole
    (darker or lighter than background) improves contrast, keeping hue +
    saturation constant. Returns the first hex that meets min_ratio."""
    r, g, b = _hex_to_rgb01(color)
    h, lit, sat = colorsys.rgb_to_hls(r, g, b)
    br, bg, bb = _hex_to_rgb01(background)
    _, bg_lit, _ = colorsys.rgb_to_hls(br, bg, bb)
    direction = -1 if bg_lit > 0.5 else 1  # darker on light bg, lighter on dark
    step = 0.02
    for _ in range(50):
        lit = max(0.0, min(1.0, lit + step * direction))
        nr, ng, nb = colorsys.hls_to_rgb(h, lit, sat)
        candidate = _rgb01_to_hex(nr, ng, nb)
        if contrast_ratio(candidate, background) >= min_ratio:
            return candidate
        if lit in (0.0, 1.0):
            break
    return _rgb01_to_hex(0, 0, 0) if direction == -1 else _rgb01_to_hex(1, 1, 1)


def evaluate_kit_against_surface(kit: BrandKit) -> dict:
    """Per-token AA report. Each token names the foreground/background pair
    being checked and which AA threshold applies (text vs UI)."""
    pairs = [
        ("primary_on_surface", kit.primary, kit.surface, AA_UI),
        ("white_on_primary",   kit.surface, kit.primary, AA_TEXT),
        ("secondary_on_surface", kit.secondary, kit.surface, AA_UI),
        ("accent_on_surface", kit.accent, kit.surface, AA_UI),
        ("text_on_surface", kit.text, kit.surface, AA_TEXT),
        ("text_muted_on_surface", kit.text_muted, kit.surface, AA_TEXT),
        ("text_on_surface_alt", kit.text, kit.surface_alt, AA_TEXT),
    ]
    tokens = []
    for name, fg, bg, threshold in pairs:
        ratio = contrast_ratio(fg, bg)
        passes = ratio >= threshold
        token: dict = {
            "token": name,
            "fg": fg,
            "bg": bg,
            "ratio": ratio,
            "threshold": threshold,
            "passes_aa": passes,
        }
        if not passes:
            token["suggested"] = suggest_substitute(fg, background=bg, min_ratio=threshold)
        tokens.append(token)
    return {"all_pass": all(t["passes_aa"] for t in tokens), "tokens": tokens}
```

- [ ] **Step 5: Run tests**

```bash
make test ARGS='tests/branding/test_contrast.py -v'
```
Expected: PASS (all four tests).

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml src/branding/contrast.py tests/branding/test_contrast.py
git commit -m "feat(branding): WCAG-AA contrast math + hue-preserving substitute generator

Adds playwright, wcag-contrast-ratio, Pillow, scikit-learn deps. Substitute
generator walks the lightness axis preserving hue."
```

---

### Task 7: DOM scraper (fixture-driven, no Playwright yet)

**Files:**
- Create: `tests/branding/fixtures/serif_university.html`
- Create: `tests/branding/fixtures/sans_hospital.html`
- Create: `src/branding/scraper.py`
- Create: `tests/branding/test_scraper.py`

- [ ] **Step 1: Build fixture HTML pages**

Create `tests/branding/fixtures/serif_university.html`:

```html
<!doctype html>
<html><head>
  <title>Veritas University</title>
  <meta name="theme-color" content="#a51c30">
  <link rel="icon" type="image/svg+xml" href="/assets/shield.svg">
  <link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">
  <meta property="og:image" content="https://example.edu/og.png">
  <meta property="og:site_name" content="Veritas University">
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Crimson+Text:wght@400;700&family=Inter:wght@400&display=swap">
  <style>
    body { font-family: 'Inter', sans-serif; color: #111827; background: #ffffff; }
    h1, h2 { font-family: 'Crimson Text', serif; color: #a51c30; }
    .cta { background: #a51c30; color: #fff; border-radius: 6px; }
    .accent { background: #d4a017; }
  </style>
</head><body>
  <header><h1>Veritas University</h1></header>
  <a class="cta">Apply</a>
</body></html>
```

Create `tests/branding/fixtures/sans_hospital.html`:

```html
<!doctype html>
<html><head>
  <title>Beacon Medical Center</title>
  <meta name="theme-color" content="#0066b2">
  <link rel="icon" href="/favicon.ico">
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600&display=swap">
  <style>
    body { font-family: 'Source Sans 3', sans-serif; color: #1a1a1a; background: #ffffff; }
    h1 { font-family: 'Source Sans 3', sans-serif; color: #0066b2; }
    .cta { background: #0066b2; border-radius: 4px; color: #fff; }
  </style>
</head><body>
  <header><h1>Beacon Medical Center</h1></header>
</body></html>
```

- [ ] **Step 2: Write the failing test**

Create `tests/branding/test_scraper.py`:

```python
from pathlib import Path

from branding.scraper import scrape_html

FIXTURES = Path(__file__).parent / "fixtures"


def test_scraper_extracts_theme_color_and_fonts_from_serif_fixture():
    html = (FIXTURES / "serif_university.html").read_text()
    candidates = scrape_html(html, base_url="https://example.edu")
    assert "#a51c30" in candidates["theme_colors"]
    families = {f["family"] for f in candidates["google_fonts"]}
    assert "Crimson Text" in families and "Inter" in families
    icons = candidates["icons"]
    assert any(i["href"].endswith("/assets/shield.svg") and i["type"] == "image/svg+xml" for i in icons)
    assert any(i["href"].endswith("apple-touch-icon.png") for i in icons)
    assert candidates["og_image"] == "https://example.edu/og.png"
    assert candidates["site_name"] == "Veritas University"


def test_scraper_handles_hospital_fixture():
    html = (FIXTURES / "sans_hospital.html").read_text()
    c = scrape_html(html, base_url="https://example.org")
    assert "#0066b2" in c["theme_colors"]
    assert any(f["family"] == "Source Sans 3" for f in c["google_fonts"])
```

- [ ] **Step 3: Run test to verify it fails**

```bash
make test ARGS='tests/branding/test_scraper.py -v'
```
Expected: FAIL with `ImportError`.

- [ ] **Step 4: Implement the scraper**

Create `src/branding/scraper.py`:

```python
"""Pure HTML/CSS scraper for brand candidates. No network, no browser.

Operates on already-rendered HTML (Playwright produces it in Task 8).
Kept browser-free so unit tests can run against fixture files.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urljoin


_GOOGLE_FONTS_RE = re.compile(
    r"fonts\.googleapis\.com/css2?\?family=([^&\"']+)"
)
_FAMILY_WEIGHT_RE = re.compile(r"([^:]+)(?::wght@([\d;]+))?")


def _parse_google_fonts_href(href: str) -> list[dict]:
    out = []
    for match in _GOOGLE_FONTS_RE.finditer(href):
        for fam in match.group(1).split("&family="):
            m = _FAMILY_WEIGHT_RE.match(fam)
            if not m:
                continue
            family = m.group(1).replace("+", " ").strip()
            weights_str = m.group(2) or "400"
            weights = [int(w) for w in weights_str.split(";") if w.isdigit()]
            for w in weights or [400]:
                out.append({"family": family, "source": "google", "weight": w})
    return out


class _ScrapeParser(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__()
        self.base_url = base_url
        self.theme_colors: list[str] = []
        self.icons: list[dict] = []
        self.google_fonts: list[dict] = []
        self.og_image: str | None = None
        self.site_name: str | None = None
        self.title: str | None = None
        self._in_style = False
        self._style_buf: list[str] = []
        self._in_title = False
        self._title_buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "meta":
            if attr.get("name") == "theme-color" and "content" in attr:
                self.theme_colors.append(attr["content"].lower())
            elif attr.get("property") == "og:image" and "content" in attr:
                self.og_image = attr["content"]
            elif attr.get("property") == "og:site_name" and "content" in attr:
                self.site_name = attr["content"]
        elif tag == "link":
            rel = attr.get("rel", "").lower()
            href = attr.get("href", "")
            if not href:
                return
            if "icon" in rel or rel == "apple-touch-icon":
                self.icons.append({
                    "href": urljoin(self.base_url, href),
                    "rel": rel,
                    "type": attr.get("type", ""),
                    "sizes": attr.get("sizes", ""),
                })
            if "fonts.googleapis.com" in href:
                self.google_fonts.extend(_parse_google_fonts_href(href))
        elif tag == "style":
            self._in_style = True
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False
        elif tag == "title":
            self._in_title = False
            self.title = "".join(self._title_buf).strip() or None

    def handle_data(self, data):
        if self._in_style:
            self._style_buf.append(data)
        if self._in_title:
            self._title_buf.append(data)

    def finalize(self) -> None:
        css = "\n".join(self._style_buf)
        # Pick up hex colors used in CSS as additional candidates.
        for m in re.finditer(r"#([0-9a-fA-F]{6})\b", css):
            self.theme_colors.append("#" + m.group(1).lower())


def scrape_html(html: str, *, base_url: str) -> dict:
    parser = _ScrapeParser(base_url)
    parser.feed(html)
    parser.finalize()
    # de-dupe preserving order
    seen: set[str] = set()
    theme = [c for c in parser.theme_colors if not (c in seen or seen.add(c))]
    return {
        "theme_colors": theme,
        "icons": parser.icons,
        "google_fonts": parser.google_fonts,
        "og_image": parser.og_image,
        "site_name": parser.site_name or parser.title,
    }
```

- [ ] **Step 5: Run tests**

```bash
make test ARGS='tests/branding/test_scraper.py -v'
```
Expected: PASS (both tests).

- [ ] **Step 6: Commit**

```bash
git add tests/branding/fixtures/ src/branding/scraper.py tests/branding/test_scraper.py
git commit -m "feat(branding): HTML scraper for theme-color, fonts, icons, OG metadata

Pure stdlib HTMLParser — no network, no browser. Operates on rendered HTML
so Playwright in the next task can hand it in directly."
```

---

### Task 8: Playwright render + screenshot palette

**Files:**
- Create: `src/branding/palette.py`
- Create: `src/branding/extractor.py`
- Create: `tests/branding/test_palette.py`

- [ ] **Step 1: Write the failing test for palette sampling**

Create `tests/branding/test_palette.py`:

```python
from io import BytesIO

from PIL import Image

from branding.palette import sample_palette


def _solid_image(color: tuple[int, int, int], size=(64, 64)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_sample_palette_returns_dominant_color():
    png = _solid_image((165, 28, 48))  # crimson
    palette = sample_palette(png, k=3)
    assert any(c.lower() == "#a51c30" for c in palette)


def test_sample_palette_returns_k_colors():
    png = _solid_image((255, 255, 255))
    palette = sample_palette(png, k=5)
    assert len(palette) == 5
```

- [ ] **Step 2: Run test to verify it fails**

```bash
make test ARGS='tests/branding/test_palette.py -v'
```
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement `palette.py`**

Create `src/branding/palette.py`:

```python
"""K-means dominant color extraction from a PNG screenshot."""
from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image
from sklearn.cluster import KMeans


def sample_palette(png_bytes: bytes, *, k: int = 5) -> list[str]:
    """Return up to k dominant hex colors, ordered by cluster size desc."""
    img = Image.open(BytesIO(png_bytes)).convert("RGB")
    img.thumbnail((256, 256))  # cheap downsample — keep dominant signal, drop pixel cost
    pixels = np.asarray(img).reshape(-1, 3).astype(float)
    if len(pixels) == 0:
        return []
    actual_k = min(k, len(pixels))
    km = KMeans(n_clusters=actual_k, n_init=4, random_state=0).fit(pixels)
    counts = np.bincount(km.labels_)
    order = np.argsort(-counts)
    centers = km.cluster_centers_[order]
    return [
        "#{:02x}{:02x}{:02x}".format(int(r), int(g), int(b))
        for r, g, b in centers
    ]
```

- [ ] **Step 4: Run palette tests**

```bash
make test ARGS='tests/branding/test_palette.py -v'
```
Expected: PASS (both tests).

- [ ] **Step 5: Implement `extractor.py` (Playwright wrapper)**

Create `src/branding/extractor.py`:

```python
"""Playwright-driven page render. Returns (html, screenshot_png).

Imported lazily so tests that don't exercise Playwright don't pay the
import cost. Real use is from src/branding/pipeline.py.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class RenderResult:
    html: str
    screenshot_png: bytes
    final_url: str


def render_page(url: str, *, timeout_ms: int = 20_000) -> RenderResult:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            html = page.content()
            png = page.screenshot(full_page=False, type="png")
            final_url = page.url
        finally:
            browser.close()
    return RenderResult(html=html, screenshot_png=png, final_url=final_url)
```

There's no unit test for `extractor.render_page` — it depends on a real browser. The end-to-end smoke test in Phase 4 exercises it.

- [ ] **Step 6: Commit**

```bash
git add src/branding/palette.py src/branding/extractor.py tests/branding/test_palette.py
git commit -m "feat(branding): screenshot palette extraction (k-means) + Playwright render wrapper"
```

---

### Task 9: Vision prompt + LLM client.call_vision()

**Files:**
- Create: `src/llm/prompts/brand_extract.py`
- Modify: `src/llm/client.py`
- Create: `tests/branding/test_vision_call.py`

- [ ] **Step 1: Write the vision prompt**

Create `src/llm/prompts/brand_extract.py`:

```python
"""Versioned prompt for institution-brand extraction.

Bump PROMPT_VERSION on any text change. The audit log stores both
PROMPT_ID and PROMPT_VERSION on each llm_calls row.
"""

PROMPT_ID = "brand_extract"
PROMPT_VERSION = "brand_extract@v1"

SYSTEM = """You extract a complete brand identity kit from a webpage screenshot
and a set of scraped candidates. Return JSON only, matching the schema you've
been given. Be conservative — when in doubt, return more candidates rather than
fewer; the analyst will choose.

Guidelines:
- "primary" is the color used for the institution's main CTAs and logo;
  prefer it over hero-image background colors.
- "secondary" is a darker neutral used for chrome (navs, footers).
- "accent" is a brighter color used for highlights — typically only one.
- Pick fonts that are actually loaded on the page (Google Fonts links provided);
  do not invent foundry names.
- light_dark_intent: "dark" only when the page itself is dark-first.
- radius_px: pick 4 (sharp), 6 (default), or 10 (rounded) based on button corners.
"""


def user_message(
    *,
    url: str,
    scraped_theme_colors: list[str],
    scraped_palette: list[str],
    scraped_fonts: list[dict],
    site_name: str | None,
) -> str:
    return (
        f"URL: {url}\n"
        f"Site name: {site_name or 'unknown'}\n"
        f"Theme-color meta tags: {scraped_theme_colors}\n"
        f"Screenshot k-means palette (most-dominant first): {scraped_palette}\n"
        f"Loaded Google Fonts: {scraped_fonts}\n\n"
        "Return a BrandKitCandidates JSON object."
    )
```

- [ ] **Step 2: Add `call_vision()` to `src/llm/client.py`**

Append after the existing `call(...)` function:

```python
def call_vision(
    *,
    provider: ProviderName,
    prompt_id: str,
    prompt_version: str,
    model: str,
    system: str,
    user_text: str,
    image_png: bytes,
    schema: dict | None = None,
    submission_id: str | None = None,
    max_tokens: int = 2048,
    provider_factory: Callable[[ProviderName], Provider] | None = None,
) -> LLMResult:
    """Vision-augmented LLM call. Audits identically to call(); the image
    bytes are included in the input hash via base64 in the serialized blob."""
    import base64
    image_b64 = base64.b64encode(image_png).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image_b64}},
                {"type": "text", "text": user_text},
            ],
        }
    ]
    return call(
        provider=provider,
        prompt_id=prompt_id,
        prompt_version=prompt_version,
        model=model,
        system=system,
        messages=messages,
        submission_id=submission_id,
        max_tokens=max_tokens,
        provider_factory=provider_factory,
    )
```

The existing `call()` already serializes messages for hashing — image bytes are hashed via the base64 string in the serialized payload.

- [ ] **Step 3: Write the test for `call_vision` audit-logging**

Create `tests/branding/test_vision_call.py`. Stubs the Anthropic SDK directly (the existing test pattern — see `tests/deidentify/test_llm_verification.py` for prior art):

```python
from db.models import LLMCall
from db.session import SessionLocal
from llm.client import LLMResult, call_vision


class _StubAnthropic:
    """Mimics the surface of `anthropic.Anthropic` used by client.call()."""

    def __init__(self):
        self.messages = self
        self.last_call_kwargs = None

    def create(self, **kwargs):
        self.last_call_kwargs = kwargs

        class _Block:
            text = '{"ok": true}'

        class _Usage:
            input_tokens = 10
            output_tokens = 5

        class _Response:
            content = [_Block()]
            usage = _Usage()

        return _Response()


def test_call_vision_writes_llm_call_row_and_serializes_image():
    stub = _StubAnthropic()
    result = call_vision(
        prompt_id="brand_extract",
        prompt_version="brand_extract@v1",
        model="claude-opus-4-7",
        system="extract a brand kit",
        user_text="here is a page",
        image_png=b"\x89PNG\r\n\x1a\nfake",
        client_factory=lambda: stub,
    )
    assert isinstance(result, LLMResult)
    # Image is the first content block in the user message
    sent_messages = stub.last_call_kwargs["messages"]
    assert sent_messages[0]["content"][0]["type"] == "image"
    # Audit row was written
    with SessionLocal() as s:
        rows = s.query(LLMCall).all()
        assert len(rows) == 1
        assert rows[0].prompt_id == "brand_extract"
```

- [ ] **Step 4: Run tests**

```bash
make test ARGS='tests/branding/test_vision_call.py -v'
```
Expected: PASS. If the test fails due to a naming mismatch in `llm.providers`, fix the test imports and re-run.

- [ ] **Step 5: Commit**

```bash
git add src/llm/prompts/brand_extract.py src/llm/client.py tests/branding/test_vision_call.py
git commit -m "feat(llm): call_vision() — image + text via existing gateway

Reuses call() for audit logging. Image bytes go through the serialized
input payload so the SHA hash includes them."
```

---

### Task 10: Pipeline orchestration + asset writer + POST /api/admin/brand/extract

**Files:**
- Create: `src/branding/assets.py`
- Create: `src/branding/pipeline.py`
- Modify: `src/web/brand_routes.py`
- Modify: `src/config.py` (add env flag)
- Create: `tests/branding/test_pipeline.py`
- Create: `tests/branding/test_extract_endpoint.py`

- [ ] **Step 1: Implement the asset writer**

Create `src/branding/assets.py`:

```python
"""Content-addressed brand asset storage. Mirrors STORAGE_DIR/llm/ pattern."""
from __future__ import annotations

import hashlib
import mimetypes
from pathlib import Path

import httpx

from config import get_settings
from db.models import BrandAsset


def _brand_blob_dir() -> Path:
    base = get_settings().storage_dir / "brand"
    base.mkdir(parents=True, exist_ok=True)
    return base


def fetch_and_store_asset(
    session, *, version_id: int, url: str, kind: str, max_bytes: int = 2_000_000
) -> BrandAsset | None:
    """Fetch a remote asset, persist to {STORAGE_DIR}/brand/{sha256}.{ext},
    write a BrandAsset row. Returns None if the fetch fails or exceeds max_bytes."""
    try:
        r = httpx.get(url, timeout=10.0, follow_redirects=True)
        r.raise_for_status()
    except (httpx.HTTPError, ValueError):
        return None
    body = r.content
    if len(body) > max_bytes:
        return None
    mime = r.headers.get("content-type", "").split(";")[0] or mimetypes.guess_type(url)[0] or "application/octet-stream"
    sha = hashlib.sha256(body).hexdigest()
    ext = mimetypes.guess_extension(mime) or ""
    target = _brand_blob_dir() / f"{sha}{ext}"
    if not target.exists():
        target.write_bytes(body)
    asset = BrandAsset(
        version_id=version_id,
        kind=kind,
        sha256=sha,
        mime_type=mime,
        byte_size=len(body),
        metadata_json={"source_url": url},
    )
    session.add(asset)
    session.flush()
    return asset
```

- [ ] **Step 2: Add env flag to `src/config.py`**

Add to the existing Settings class:

```python
    brand_admin_enabled: bool = False  # OPEN-B1 — gates /api/admin/brand/* until auth lands
```

- [ ] **Step 3: Implement the pipeline**

Create `src/branding/pipeline.py`:

```python
"""End-to-end brand extraction: render → scrape → palette → vision → contrast.

Runs as a FastAPI BackgroundTask. Writes a brand_kit_versions row with
confirmed_at = null; analyst confirms via the wizard."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Callable

from audit.log import record_event
from branding.assets import fetch_and_store_asset
from branding.contrast import evaluate_kit_against_surface
from branding.extractor import render_page
from branding.models import BrandKit, BrandKitCandidates, FontRef
from branding.palette import sample_palette
from branding.scraper import scrape_html
from db.models import BrandKitVersion
from db.session import SessionLocal
from llm import client as llm_client
from llm.prompts import brand_extract


def extract_and_score(
    url: str,
    *,
    guidelines_url: str | None = None,
    render: Callable = render_page,
) -> int:
    """Run the full pipeline. Returns the new brand_kit_versions.id.
    Caller hands the id back to the wizard for Step 3 (token confirmation)."""

    record_event("brand.extract_started", event_data={"url": url})

    rendered = render(url)
    candidates = scrape_html(rendered.html, base_url=rendered.final_url)
    palette = sample_palette(rendered.screenshot_png, k=6)

    # Vision call via LLM gateway.
    user_text = brand_extract.user_message(
        url=rendered.final_url,
        scraped_theme_colors=candidates["theme_colors"],
        scraped_palette=palette,
        scraped_fonts=candidates["google_fonts"],
        site_name=candidates["site_name"],
    )
    vision = llm_client.call_vision(
        provider="anthropic_direct",
        prompt_id=brand_extract.PROMPT_ID,
        prompt_version=brand_extract.PROMPT_VERSION,
        model="claude-opus-4-7",
        system=brand_extract.SYSTEM,
        user_text=user_text,
        image_png=rendered.screenshot_png,
    )
    cand = BrandKitCandidates.model_validate_json(vision.text)

    # Build a default applied_kit from the top candidate per token, with surfaces
    # derived from the light_dark_intent. Analyst will override in Step 3.
    if cand.light_dark_intent == "dark":
        surface, surface_alt, text, text_muted = "#0c0c10", "#1a1a22", "#e5e7eb", "#9ca3af"
    else:
        surface, surface_alt, text, text_muted = "#ffffff", "#f7f7f7", "#111827", "#6b7280"

    applied = BrandKit(
        primary=cand.primary_candidates[0],
        secondary=cand.secondary_candidates[0],
        accent=cand.accent_candidates[0],
        surface=surface,
        surface_alt=surface_alt,
        text=text,
        text_muted=text_muted,
        heading_font=cand.heading_font_candidates[0],
        body_font=cand.body_font_candidates[0],
        radius_px=cand.radius_px,
        logo_asset_id=None,
        favicon_asset_id=None,
        light_dark_intent=cand.light_dark_intent,
    )
    report = evaluate_kit_against_surface(applied)

    with SessionLocal() as s:
        version = BrandKitVersion(
            source_url=url,
            source_guidelines_url=guidelines_url,
            extracted_at=datetime.utcnow(),
            raw_kit=cand.model_dump(mode="json"),
            applied_kit=applied.model_dump(mode="json"),
            contrast_report=report,
            llm_call_id=vision.llm_call_id,
        )
        s.add(version)
        s.flush()

        # Fetch the SVG logo (preferred) and favicon if present.
        svg_icons = [i for i in candidates["icons"] if i.get("type") == "image/svg+xml"]
        any_icons = svg_icons or candidates["icons"]
        if any_icons:
            asset = fetch_and_store_asset(
                s, version_id=version.id, url=any_icons[0]["href"], kind="logo"
            )
            if asset is not None:
                applied = applied.model_copy(update={"logo_asset_id": asset.id})
                version.applied_kit = applied.model_dump(mode="json")
        s.commit()
        version_id = version.id

    record_event(
        "brand.extract_completed",
        event_data={"url": url, "version_id": version_id, "all_pass": report["all_pass"]},
    )
    return version_id
```

- [ ] **Step 4: Write the pipeline test (with mocked render + LLM)**

Create `tests/branding/test_pipeline.py`:

```python
import json
from pathlib import Path

from branding.extractor import RenderResult
from branding.models import BrandKitCandidates
from branding.pipeline import extract_and_score
from db.models import BrandKitVersion
from db.session import SessionLocal
from llm.providers import Provider

FIXTURES = Path(__file__).parent / "fixtures"


class _StubAnthropic:
    """Stand-in for anthropic.Anthropic.messages.create — see Task 9 Step 3."""

    def __init__(self):
        self.messages = self

    def create(self, **kwargs):
        payload = BrandKitCandidates(
            primary_candidates=["#a51c30"],
            secondary_candidates=["#1e1e1e"],
            accent_candidates=["#7a5c0d"],
            heading_font_candidates=[{"family": "Crimson Text", "source": "google", "weight": 700}],
            body_font_candidates=[{"family": "Inter", "source": "google", "weight": 400}],
            light_dark_intent="light",
            radius_px=6,
            rationale="dominant CTA is crimson",
        )

        class _Block:
            text = payload.model_dump_json()

        class _Usage:
            input_tokens = 200
            output_tokens = 80

        class _Response:
            content = [_Block()]
            usage = _Usage()

        return _Response()


def test_pipeline_writes_version_with_applied_kit(monkeypatch):
    html = (FIXTURES / "serif_university.html").read_text()
    # 1x1 white PNG so palette sampler runs but doesn't dominate decisions
    import base64
    png = base64.b64decode(
        b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII="
    )

    def fake_render(url, **kw):
        return RenderResult(html=html, screenshot_png=png, final_url=url)

    # Pipeline calls llm_client.call_vision directly; patch it to inject the
    # stub Anthropic client.
    from llm import client as llm_client
    real_call_vision = llm_client.call_vision

    def vision_with_stub(**kw):
        return real_call_vision(client_factory=lambda: _StubAnthropic(), **kw)

    monkeypatch.setattr(llm_client, "call_vision", vision_with_stub)

    version_id = extract_and_score("https://example.edu", render=fake_render)

    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        assert v is not None
        assert v.confirmed_at is None  # draft
        assert v.applied_kit["primary"] == "#a51c30"
        assert v.contrast_report["all_pass"] is True
        assert v.raw_kit["primary_candidates"] == ["#a51c30"]
```

- [ ] **Step 5: Run pipeline test**

```bash
make test ARGS='tests/branding/test_pipeline.py -v'
```
Expected: PASS.

- [ ] **Step 6: Add the POST /api/admin/brand/extract endpoint**

In `src/web/brand_routes.py`, append:

```python
import os
from fastapi import BackgroundTasks
from pydantic import BaseModel, HttpUrl

from branding.pipeline import extract_and_score
from db.models import BrandKitVersion


def _require_admin_enabled():
    # OPEN-B1: real RBAC will replace this. Until auth lands, gate via env.
    if os.environ.get("BRAND_ADMIN_ENABLED", "").lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=404, detail="not found")


class ExtractRequest(BaseModel):
    url: HttpUrl
    guidelines_url: HttpUrl | None = None


@router.post("/api/admin/brand/extract")
def post_extract(req: ExtractRequest, bg: BackgroundTasks) -> dict:
    _require_admin_enabled()
    # Sync invocation for now — easier to wire the wizard's status polling.
    # Move to background after R8 when Arq lands (mirrors pipeline.py pattern).
    version_id = extract_and_score(str(req.url), guidelines_url=str(req.guidelines_url) if req.guidelines_url else None)
    return {"version_id": version_id}


@router.get("/api/admin/brand/extract/{version_id}")
def get_extract_status(version_id: int) -> dict:
    _require_admin_enabled()
    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        if v is None:
            raise HTTPException(status_code=404, detail="version not found")
        return {
            "version_id": v.id,
            "status": "ready" if v.confirmed_at is None else "confirmed",
            "raw_kit": v.raw_kit,
            "applied_kit": v.applied_kit,
            "contrast_report": v.contrast_report,
        }
```

- [ ] **Step 7: Endpoint smoke test**

Create `tests/branding/test_extract_endpoint.py`:

```python
import os
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from branding.extractor import RenderResult
from branding.models import BrandKitCandidates
from llm.providers import Provider
from web.app import app

FIXTURES = Path(__file__).parent / "fixtures"


class _StubAnthropic:
    def __init__(self):
        self.messages = self

    def create(self, **kw):
        payload = BrandKitCandidates(
            primary_candidates=["#0066b2"],
            secondary_candidates=["#1a1a1a"],
            accent_candidates=["#888888"],
            heading_font_candidates=[{"family": "Source Sans 3", "source": "google", "weight": 600}],
            body_font_candidates=[{"family": "Source Sans 3", "source": "google", "weight": 400}],
            light_dark_intent="light", radius_px=4, rationale="",
        )

        class _Block:
            text = payload.model_dump_json()

        class _Usage:
            input_tokens = 100
            output_tokens = 40

        class _Response:
            content = [_Block()]
            usage = _Usage()

        return _Response()


def test_extract_endpoint_requires_admin_flag():
    client = TestClient(app)
    os.environ.pop("BRAND_ADMIN_ENABLED", None)
    r = client.post("/api/admin/brand/extract", json={"url": "https://example.org"})
    assert r.status_code == 404


def test_extract_endpoint_runs_pipeline(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    html = (FIXTURES / "sans_hospital.html").read_text()
    import base64
    png = base64.b64decode(b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=")

    from branding import pipeline
    monkeypatch.setattr(pipeline, "render_page", lambda url, **kw: RenderResult(html=html, screenshot_png=png, final_url=url))

    from llm import client as llm_client
    real = llm_client.call_vision
    monkeypatch.setattr(llm_client, "call_vision", lambda **kw: real(client_factory=lambda: _StubAnthropic(), **kw))

    client = TestClient(app)
    r = client.post("/api/admin/brand/extract", json={"url": "https://beacon.example.org"})
    assert r.status_code == 200
    version_id = r.json()["version_id"]

    status = client.get(f"/api/admin/brand/extract/{version_id}")
    assert status.status_code == 200
    body = status.json()
    assert body["status"] == "ready"
    assert body["applied_kit"]["primary"] == "#0066b2"
```

- [ ] **Step 8: Run endpoint tests**

```bash
make test ARGS='tests/branding/test_extract_endpoint.py -v'
```
Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add src/branding/assets.py src/branding/pipeline.py src/config.py src/web/brand_routes.py tests/branding/test_pipeline.py tests/branding/test_extract_endpoint.py
git commit -m "feat(branding): extraction pipeline + POST /api/admin/brand/extract

End-to-end: Playwright render → scraper → palette → vision LLM → contrast.
Gated by BRAND_ADMIN_ENABLED env flag (OPEN-B1)."
```

**Phase 2 checkpoint:** The pipeline produces a draft kit row given any URL. Run:
```bash
make test
```
All branding tests must pass.

---

## Phase 3 — Frontend setup wizard

Goal at end of Phase 3: an admin can navigate to `/admin/brand`, enter an institution URL, walk through extract → confirm tokens → preview → confirm, and end with the chrome themed to the new kit.

### Task 11: Confirm endpoint + asset serving endpoint

**Files:**
- Modify: `src/web/brand_routes.py`
- Create: `tests/branding/test_confirm_endpoint.py`

- [ ] **Step 1: Write the test**

Create `tests/branding/test_confirm_endpoint.py`:

```python
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from db.models import BrandAsset, BrandKitVersion, InstitutionBrand
from db.session import SessionLocal
from web.app import app


def _seed_version() -> int:
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            extracted_at=datetime.utcnow(),
            raw_kit={"primary_candidates": ["#a51c30"]},
            applied_kit={
                "primary": "#a51c30", "secondary": "#1e1e1e", "accent": "#7a5c0d",
                "surface": "#ffffff", "surface_alt": "#f7f7f7",
                "text": "#111827", "text_muted": "#6b7280",
                "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
                "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
                "radius_px": 6, "logo_asset_id": None, "favicon_asset_id": None,
                "light_dark_intent": "light",
            },
            contrast_report={"all_pass": True, "tokens": []},
        )
        s.add(v); s.commit(); return v.id


def test_confirm_flips_active_pointer(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    version_id = _seed_version()
    client = TestClient(app)
    r = client.post(
        f"/api/admin/brand/version/{version_id}/confirm",
        json={
            "applied_kit": {
                "primary": "#a51c30", "secondary": "#1e1e1e", "accent": "#7a5c0d",
                "surface": "#ffffff", "surface_alt": "#f7f7f7",
                "text": "#111827", "text_muted": "#6b7280",
                "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
                "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
                "radius_px": 6, "logo_asset_id": None, "favicon_asset_id": None,
                "light_dark_intent": "light",
            },
            "per_token_decisions": [],
        },
    )
    assert r.status_code == 200
    assert r.json()["active_version_id"] == version_id

    with SessionLocal() as s:
        brand = s.get(InstitutionBrand, 1)
        assert brand.active_version_id == version_id
        v = s.get(BrandKitVersion, version_id)
        assert v.confirmed_at is not None


def test_assets_endpoint_serves_bytes(tmp_path, monkeypatch):
    # Direct insertion: skip the upload path and just write bytes to STORAGE_DIR/brand/
    from config import get_settings
    blob_dir = get_settings().storage_dir / "brand"
    blob_dir.mkdir(parents=True, exist_ok=True)
    sha = "a" * 64
    (blob_dir / f"{sha}.png").write_bytes(b"\x89PNG")
    version_id = _seed_version()
    with SessionLocal() as s:
        s.add(BrandAsset(
            version_id=version_id, kind="logo", sha256=sha,
            mime_type="image/png", byte_size=4, metadata_json={},
        )); s.commit()

    client = TestClient(app)
    r = client.get(f"/api/brand/assets/{sha}")
    assert r.status_code == 200
    assert r.content.startswith(b"\x89PNG")
```

- [ ] **Step 2: Run test to verify it fails**

```bash
make test ARGS='tests/branding/test_confirm_endpoint.py -v'
```
Expected: FAIL (endpoints not implemented).

- [ ] **Step 3: Implement the endpoints**

Append to `src/web/brand_routes.py`:

```python
from datetime import datetime
from fastapi.responses import FileResponse
from sqlalchemy import select

from branding.contrast import evaluate_kit_against_surface
from config import get_settings
from db.models import BrandAsset


class ConfirmRequest(BaseModel):
    applied_kit: dict
    per_token_decisions: list[dict] = []  # forward-compat audit payload


@router.post("/api/admin/brand/version/{version_id}/confirm")
def post_confirm(version_id: int, req: ConfirmRequest) -> dict:
    _require_admin_enabled()
    kit = BrandKit.model_validate(req.applied_kit)
    report = evaluate_kit_against_surface(kit)
    if not report["all_pass"]:
        failing = [t["token"] for t in report["tokens"] if not t["passes_aa"]]
        raise HTTPException(status_code=422, detail=f"AA failures: {failing}")

    with SessionLocal() as s:
        version = s.get(BrandKitVersion, version_id)
        if version is None:
            raise HTTPException(status_code=404, detail="version not found")
        version.applied_kit = kit.model_dump(mode="json")
        version.contrast_report = report
        version.confirmed_at = datetime.utcnow()
        brand = s.get(InstitutionBrand, 1)
        if brand is None:
            brand = InstitutionBrand(id=1, active_version_id=version_id)
            s.add(brand)
        else:
            brand.active_version_id = version_id
        s.commit()
        record_event(
            "brand.kit_confirmed",
            event_data={"version_id": version_id, "decisions": req.per_token_decisions},
        )
        return {"active_version_id": version_id}


@router.get("/api/brand/assets/{sha256}")
def get_asset(sha256: str):
    with SessionLocal() as s:
        asset = s.execute(select(BrandAsset).where(BrandAsset.sha256 == sha256)).scalar_one_or_none()
        if asset is None:
            raise HTTPException(status_code=404, detail="asset not found")
        path = get_settings().storage_dir / "brand"
        # Find the file by sha prefix (extension is unknown to the client).
        match = next(path.glob(f"{sha256}*"), None)
        if match is None:
            raise HTTPException(status_code=404, detail="blob missing")
        return FileResponse(
            path=match,
            media_type=asset.mime_type,
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )
```

Also add at the top of the file: `from audit.log import record_event`.

- [ ] **Step 4: Run tests**

```bash
make test ARGS='tests/branding/test_confirm_endpoint.py -v'
```
Expected: PASS (both tests).

- [ ] **Step 5: Commit**

```bash
git add src/web/brand_routes.py tests/branding/test_confirm_endpoint.py
git commit -m "feat(api): POST confirm + GET assets endpoints

Confirm re-runs AA check server-side (defense in depth) and refuses any kit
with failing tokens. Asset endpoint serves content-addressed bytes with
long Cache-Control."
```

---

### Task 12: Wizard Steps 1 + 2 (URL input + extract progress)

**Files:**
- Create: `frontend/src/hooks/useBrandExtract.ts`
- Create: `frontend/src/pages/admin/BrandSetupPage.tsx`
- Modify: `frontend/src/App.tsx` (add `/admin/brand` route)
- Modify: `frontend/src/api/client.ts` (add extract + status fns)

- [ ] **Step 1: Add API functions**

Append to `frontend/src/api/client.ts`:

```ts
export type ExtractStatus = {
  version_id: number;
  status: "ready" | "confirmed";
  raw_kit: any;
  applied_kit: BrandKit;
  contrast_report: { all_pass: boolean; tokens: Array<{
    token: string; fg: string; bg: string; ratio: number; threshold: number;
    passes_aa: boolean; suggested?: string;
  }> };
};

export async function postBrandExtract(url: string, guidelines_url?: string): Promise<{ version_id: number }> {
  const r = await fetch("/api/admin/brand/extract", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, guidelines_url: guidelines_url || null }),
  });
  if (!r.ok) throw new Error(`extract failed: ${r.status}`);
  return r.json();
}

export async function getBrandExtractStatus(version_id: number): Promise<ExtractStatus> {
  const r = await fetch(`/api/admin/brand/extract/${version_id}`);
  if (!r.ok) throw new Error(`status failed: ${r.status}`);
  return r.json();
}

export async function postBrandConfirm(version_id: number, applied_kit: BrandKit, per_token_decisions: any[] = []): Promise<{ active_version_id: number }> {
  const r = await fetch(`/api/admin/brand/version/${version_id}/confirm`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ applied_kit, per_token_decisions }),
  });
  if (!r.ok) throw new Error(`confirm failed: ${r.status}`);
  return r.json();
}
```

- [ ] **Step 2: Implement the wizard skeleton with Steps 1 + 2**

Create `frontend/src/pages/admin/BrandSetupPage.tsx`:

```tsx
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { postBrandExtract, getBrandExtractStatus, type ExtractStatus, type BrandKit } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

type Step = "url" | "extracting" | "confirm" | "preview";

export function BrandSetupPage() {
  const [step, setStep] = useState<Step>("url");
  const [url, setUrl] = useState("");
  const [guidelinesUrl, setGuidelinesUrl] = useState("");
  const [extracted, setExtracted] = useState<ExtractStatus | null>(null);
  const [applied, setApplied] = useState<BrandKit | null>(null);

  const extractMutation = useMutation({
    mutationFn: () => postBrandExtract(url, guidelinesUrl || undefined),
    onSuccess: async ({ version_id }) => {
      const status = await getBrandExtractStatus(version_id);
      setExtracted(status);
      setApplied(status.applied_kit);
      setStep("confirm");
    },
  });

  return (
    <div className="max-w-3xl mx-auto p-6">
      <h1 className="text-2xl font-heading mb-1">Institution branding setup</h1>
      <p className="text-sm text-muted-foreground mb-6">Step {step === "url" ? 1 : step === "extracting" ? 2 : step === "confirm" ? 3 : 4} of 4</p>

      {step === "url" && (
        <Card className="p-4">
          <label className="block text-sm font-medium mb-1">Institution website URL</label>
          <input
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://www.example.edu"
            className="w-full border rounded px-3 py-2 text-sm font-mono mb-3"
          />
          <label className="block text-sm font-medium mb-1">Brand guidelines URL (optional)</label>
          <input
            type="url"
            value={guidelinesUrl}
            onChange={(e) => setGuidelinesUrl(e.target.value)}
            placeholder="https://www.example.edu/brand-guidelines.pdf"
            className="w-full border rounded px-3 py-2 text-sm font-mono mb-4"
          />
          <Button
            disabled={!url || extractMutation.isPending}
            onClick={() => { setStep("extracting"); extractMutation.mutate(); }}
          >
            Extract
          </Button>
        </Card>
      )}

      {step === "extracting" && (
        <Card className="p-4">
          <p className="font-medium mb-2">Extracting brand from {url}…</p>
          <div className="space-y-1 text-sm text-muted-foreground">
            <div>✓ Rendering page (Playwright)</div>
            <div>✓ Scraping meta + fonts</div>
            <div>✓ Sampling palette</div>
            <div>… Calling vision LLM (audit-logged)</div>
          </div>
          {extractMutation.isError && (
            <p className="text-destructive mt-3 text-sm">{String(extractMutation.error)}</p>
          )}
        </Card>
      )}

      {step === "confirm" && extracted && applied && (
        <ConfirmTokensPanel
          extracted={extracted}
          applied={applied}
          onApplied={setApplied}
          onContinue={() => setStep("preview")}
        />
      )}

      {step === "preview" && extracted && applied && (
        <PreviewAndConfirmPanel
          versionId={extracted.version_id}
          appliedKit={applied}
        />
      )}
    </div>
  );
}

// Placeholders implemented in next tasks.
function ConfirmTokensPanel(props: { extracted: ExtractStatus; applied: BrandKit; onApplied: (k: BrandKit) => void; onContinue: () => void }) {
  return <Card className="p-4"><p>Token confirmation UI in Task 13.</p><Button onClick={props.onContinue}>Continue (stub)</Button></Card>;
}
function PreviewAndConfirmPanel(props: { versionId: number; appliedKit: BrandKit }) {
  return <Card className="p-4"><p>Preview UI in Task 14.</p></Card>;
}
```

- [ ] **Step 3: Add the route**

In `frontend/src/App.tsx`, import and register the page:

```tsx
import { BrandSetupPage } from "@/pages/admin/BrandSetupPage";
// inside <Routes>:
<Route path="/admin/brand" element={<BrandSetupPage />} />
```

- [ ] **Step 4: Manual verification**

```bash
BRAND_ADMIN_ENABLED=true make dev
# in another terminal:
cd frontend && npm run dev
```
Open `http://localhost:5173/admin/brand`. Enter a fixture URL (`https://example.edu` will fail at Playwright; for now enter any URL and confirm the form transitions to the "extracting" panel). To get a successful run, point at a real URL with a small page, e.g. `https://example.com`:
- The "extracting" panel appears.
- After ~5 sec the panel switches to the stub "Token confirmation UI in Task 13."
- Check `audit_events`: `PYTHONPATH=src .venv/bin/python -c "from db.session import SessionLocal; from db.models import AuditEvent; s=SessionLocal(); [print(r.event_type) for r in s.query(AuditEvent).all()]"`. Expected: `brand.extract_started`, `brand.extract_completed`.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/api/client.ts frontend/src/pages/admin/BrandSetupPage.tsx frontend/src/App.tsx
git commit -m "feat(frontend): brand wizard Steps 1 + 2 (URL + extract progress)

Routes /admin/brand. Step 1 collects URL + optional guidelines URL.
Step 2 shows the pipeline progress while the extract POST runs."
```

---

### Task 13: Wizard Step 3 (token confirmation with AA refusal)

**Files:**
- Modify: `frontend/src/pages/admin/BrandSetupPage.tsx`
- Create: `frontend/src/lib/contrast.ts`

- [ ] **Step 1: Implement client-side contrast helper**

Create `frontend/src/lib/contrast.ts`:

```ts
function _hexToRgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  return [parseInt(h.substr(0,2),16), parseInt(h.substr(2,2),16), parseInt(h.substr(4,2),16)];
}
function _linear(v: number) {
  const x = v / 255;
  return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4);
}
function _relLuminance(hex: string) {
  const [r,g,b] = _hexToRgb(hex);
  return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b);
}
export function contrastRatio(fg: string, bg: string): number {
  const l1 = _relLuminance(fg), l2 = _relLuminance(bg);
  const [hi, lo] = l1 > l2 ? [l1, l2] : [l2, l1];
  return Number(((hi + 0.05) / (lo + 0.05)).toFixed(1));
}
export const HEX_RE = /^#[0-9a-fA-F]{6}$/;
```

- [ ] **Step 2: Replace the `ConfirmTokensPanel` stub**

Replace the placeholder `ConfirmTokensPanel` in `frontend/src/pages/admin/BrandSetupPage.tsx` with:

```tsx
import { contrastRatio, HEX_RE } from "@/lib/contrast";

const TOKEN_BG_FOR: Record<string, "surface" | "surface_alt" | "primary" | "secondary"> = {
  primary_on_surface: "surface",
  white_on_primary: "primary",
  secondary_on_surface: "surface",
  accent_on_surface: "surface",
  text_on_surface: "surface",
  text_muted_on_surface: "surface",
  text_on_surface_alt: "surface_alt",
};

function ConfirmTokensPanel({
  extracted, applied, onApplied, onContinue,
}: {
  extracted: ExtractStatus;
  applied: BrandKit;
  onApplied: (k: BrandKit) => void;
  onContinue: () => void;
}) {
  const setToken = (key: keyof BrandKit, value: string) => onApplied({ ...applied, [key]: value as any });

  // Recompute pass/fail client-side so the analyst sees instant feedback when
  // they pick a custom hex. Server re-checks on confirm.
  const checks = extracted.contrast_report.tokens.map((t) => {
    const bgKey = TOKEN_BG_FOR[t.token];
    const bg = bgKey === "primary" ? applied.primary
      : bgKey === "secondary" ? applied.secondary
      : bgKey === "surface_alt" ? applied.surface_alt
      : applied.surface;
    // pick the foreground token whose name matches t.token's prefix
    const fgField = t.token.startsWith("white_on_") ? "surface"
      : t.token.startsWith("text_muted_") ? "text_muted"
      : t.token.startsWith("text_on_") ? "text"
      : t.token.startsWith("primary_") ? "primary"
      : t.token.startsWith("secondary_") ? "secondary"
      : "accent";
    const fg = (applied as any)[fgField] as string;
    const ratio = contrastRatio(fg, bg);
    return { ...t, fg, bg, ratio, passes_aa: ratio >= t.threshold };
  });
  const anyFail = checks.some((c) => !c.passes_aa);

  const TokenSwatch = ({ name, kitKey, candidates }: { name: string; kitKey: keyof BrandKit; candidates: string[] }) => {
    const [custom, setCustom] = useState("");
    const current = applied[kitKey] as string;
    return (
      <div className="border-b py-3">
        <div className="text-sm font-medium mb-2">{name}</div>
        <div className="flex flex-wrap gap-2 items-center">
          {candidates.map((c) => (
            <button
              key={c}
              onClick={() => setToken(kitKey, c)}
              className={`flex items-center gap-2 px-2 py-1 border rounded text-xs font-mono ${current === c ? "ring-2 ring-primary" : ""}`}
            >
              <span className="w-4 h-4 rounded" style={{ background: c }} />
              {c}
            </button>
          ))}
          <input
            value={custom}
            onChange={(e) => setCustom(e.target.value)}
            onBlur={() => HEX_RE.test(custom) && setToken(kitKey, custom)}
            placeholder="#custom"
            className="px-2 py-1 border rounded text-xs font-mono w-24"
          />
        </div>
      </div>
    );
  };

  return (
    <Card className="p-4">
      <h2 className="font-medium mb-3">Confirm or substitute each token</h2>
      <p className="text-sm text-muted-foreground mb-3">
        Failing tokens must be replaced before continuing.
      </p>

      <TokenSwatch name="Primary" kitKey="primary" candidates={extracted.raw_kit.primary_candidates ?? [applied.primary]} />
      <TokenSwatch name="Secondary" kitKey="secondary" candidates={extracted.raw_kit.secondary_candidates ?? [applied.secondary]} />
      <TokenSwatch name="Accent" kitKey="accent" candidates={extracted.raw_kit.accent_candidates ?? [applied.accent]} />

      <div className="mt-4">
        <div className="text-sm font-medium mb-2">Contrast report</div>
        <ul className="text-xs space-y-1">
          {checks.map((c) => (
            <li key={c.token} className={c.passes_aa ? "text-green-700" : "text-destructive font-medium"}>
              {c.token}: {c.ratio}:1 ({c.passes_aa ? "passes" : `fails — needs ${c.threshold}`})
              {!c.passes_aa && c.suggested && (
                <button
                  onClick={() => {
                    const fgField = c.token.startsWith("text_muted_") ? "text_muted"
                      : c.token.startsWith("text_") ? "text"
                      : c.token.startsWith("primary_") ? "primary"
                      : c.token.startsWith("secondary_") ? "secondary"
                      : "accent";
                    setToken(fgField as keyof BrandKit, c.suggested!);
                  }}
                  className="ml-2 underline"
                >
                  use {c.suggested}
                </button>
              )}
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-4">
        <Button disabled={anyFail} onClick={onContinue}>
          {anyFail ? "Resolve failing tokens to continue" : "Continue to preview"}
        </Button>
      </div>
    </Card>
  );
}
```

- [ ] **Step 3: Typecheck**

```bash
cd frontend && npm run typecheck
```
Expected: PASS.

- [ ] **Step 4: Manual verification**

Walk through `/admin/brand` against a small real site. In Step 3, change the accent to an AA-failing color (e.g. `#d4a017`) and confirm:
- The contrast report row turns red.
- The "use #xxxxxx" suggested-substitute link is offered and works when clicked.
- "Continue to preview" is disabled while a token fails; re-enables once all pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/contrast.ts frontend/src/pages/admin/BrandSetupPage.tsx
git commit -m "feat(frontend): wizard Step 3 — token confirmation with AA refusal

Client-side contrast check gives instant feedback; server re-checks on confirm.
Continue button is disabled while any token fails."
```

---

### Task 14: Wizard Step 4 (live preview + confirm)

**Files:**
- Modify: `frontend/src/pages/admin/BrandSetupPage.tsx`

- [ ] **Step 1: Replace the `PreviewAndConfirmPanel` stub**

Replace the placeholder in `frontend/src/pages/admin/BrandSetupPage.tsx`:

```tsx
import { useQueryClient } from "@tanstack/react-query";
import { applyKitToRoot, loadFonts } from "@/lib/applyKit";
import { postBrandConfirm } from "@/api/client";

function PreviewAndConfirmPanel({
  versionId, appliedKit,
}: { versionId: number; appliedKit: BrandKit }) {
  const queryClient = useQueryClient();

  // Build a fake BrandResponse so applyKitToRoot can render the CSS.
  // For preview we synthesize a CSS variable string client-side so we don't
  // need a separate /api/brand/preview endpoint round-trip.
  const cssVars = useMemo(() => synthCssVars(appliedKit), [appliedKit]);

  useEffect(() => {
    const fake: any = { kit: appliedKit, css_variables: cssVars, version_id: versionId, source_url: "" };
    applyKitToRoot(fake);
    loadFonts(fake);
  }, [cssVars, appliedKit, versionId]);

  const confirmMutation = useMutation({
    mutationFn: () => postBrandConfirm(versionId, appliedKit, []),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["brand", "active"] });
    },
  });

  return (
    <Card className="p-4">
      <h2 className="font-medium mb-2">Live preview</h2>
      <p className="text-sm text-muted-foreground mb-3">
        Open any other tab in IRB Explorer to see the kit applied. Confirm
        when ready — the active brand kit flips atomically.
      </p>
      <Button onClick={() => confirmMutation.mutate()} disabled={confirmMutation.isPending}>
        {confirmMutation.isPending ? "Confirming…" : "Confirm & activate"}
      </Button>
      {confirmMutation.isSuccess && (
        <p className="text-green-700 mt-3 text-sm">
          Activated. Navigating to /admin/brand reloads the brand kit on next request.
        </p>
      )}
      {confirmMutation.isError && (
        <p className="text-destructive mt-3 text-sm">{String(confirmMutation.error)}</p>
      )}
    </Card>
  );
}

function rgbHex(hex: string) {
  const h = hex.replace("#", "");
  return [parseInt(h.substr(0,2),16), parseInt(h.substr(2,2),16), parseInt(h.substr(4,2),16)];
}
function hexToHsl(hex: string): string {
  const [R,G,B] = rgbHex(hex).map(v => v/255);
  const max = Math.max(R,G,B), min = Math.min(R,G,B), l = (max+min)/2;
  let h = 0, s = 0;
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    if (max === R) h = (G - B) / d + (G < B ? 6 : 0);
    else if (max === G) h = (B - R) / d + 2;
    else h = (R - G) / d + 4;
    h /= 6;
  }
  return `${Math.round(h*360)} ${Math.round(s*100)}% ${Math.round(l*100)}%`;
}
function synthCssVars(kit: BrandKit): string {
  return `:root {
  --primary: ${hexToHsl(kit.primary)};
  --primary-foreground: ${hexToHsl(kit.surface)};
  --secondary: ${hexToHsl(kit.secondary)};
  --secondary-foreground: ${hexToHsl(kit.surface)};
  --accent: ${hexToHsl(kit.accent)};
  --accent-foreground: ${hexToHsl(kit.surface)};
  --background: ${hexToHsl(kit.surface)};
  --foreground: ${hexToHsl(kit.text)};
  --muted: ${hexToHsl(kit.surface_alt)};
  --muted-foreground: ${hexToHsl(kit.text_muted)};
  --surface: ${hexToHsl(kit.surface)};
  --surface-alt: ${hexToHsl(kit.surface_alt)};
  --radius: ${kit.radius_px}px;
  --font-body: "${kit.body_font.family}";
  --font-heading: "${kit.heading_font.family}";
}`;
}
```

Also add the missing imports at the top of the file: `useMemo`, `useEffect` from `react`.

- [ ] **Step 2: Typecheck**

```bash
cd frontend && npm run typecheck
```
Expected: PASS.

- [ ] **Step 3: End-to-end manual verification**

With `BRAND_ADMIN_ENABLED=true make dev` and the Vite dev server running, walk the wizard against `https://example.com` (cheap site that won't slow Playwright). Confirm:
- Step 4 shows the live preview — the app chrome (visible in another tab) updates immediately to the draft kit.
- Clicking "Confirm & activate" returns success.
- Refreshing the Dashboard shows the activated kit persisting.
- `select event_type, count(*) from audit_events group by event_type` shows a `brand.kit_confirmed` row.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/pages/admin/BrandSetupPage.tsx
git commit -m "feat(frontend): wizard Step 4 — live preview + confirm

Synthesizes CSS variables client-side for instant preview without an extra
API round-trip. Confirm invalidates the brand query so chrome re-themes."
```

**Phase 3 checkpoint:** End-to-end wizard works against a real URL. Run:
```bash
make test
cd frontend && npm run typecheck
```
Both must pass.

---

## Phase 4 — Polish + verification

### Task 15: Versions list + rollback endpoint

**Files:**
- Modify: `src/web/brand_routes.py`
- Create: `tests/branding/test_rollback.py`

- [ ] **Step 1: Write the test**

Create `tests/branding/test_rollback.py`:

```python
from datetime import datetime

from fastapi.testclient import TestClient

from db.models import BrandKitVersion, InstitutionBrand
from db.session import SessionLocal
from web.app import app


def _seed(applied_primary: str) -> int:
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            extracted_at=datetime.utcnow(),
            raw_kit={},
            applied_kit={"primary": applied_primary, "secondary": "#1e1e1e", "accent": "#7a5c0d",
                "surface": "#ffffff", "surface_alt": "#f7f7f7", "text": "#111827", "text_muted": "#6b7280",
                "heading_font": {"family": "Inter", "source": "google", "weight": 700, "asset_id": None},
                "body_font": {"family": "Inter", "source": "google", "weight": 400, "asset_id": None},
                "radius_px": 6, "logo_asset_id": None, "favicon_asset_id": None, "light_dark_intent": "light"},
            contrast_report={"all_pass": True, "tokens": []},
            confirmed_at=datetime.utcnow(),
        )
        s.add(v); s.commit(); return v.id


def test_rollback_flips_pointer_to_prior_version(monkeypatch):
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")
    old = _seed("#a51c30")
    new = _seed("#0066b2")
    with SessionLocal() as s:
        s.merge(InstitutionBrand(id=1, active_version_id=new)); s.commit()

    client = TestClient(app)
    versions = client.get("/api/admin/brand/versions").json()
    assert len(versions) == 2

    r = client.post(f"/api/admin/brand/rollback/{old}")
    assert r.status_code == 200
    assert r.json()["active_version_id"] == old
    with SessionLocal() as s:
        assert s.get(InstitutionBrand, 1).active_version_id == old
```

- [ ] **Step 2: Implement endpoints**

Append to `src/web/brand_routes.py`:

```python
@router.get("/api/admin/brand/versions")
def list_versions() -> list[dict]:
    _require_admin_enabled()
    with SessionLocal() as s:
        rows = s.query(BrandKitVersion).order_by(BrandKitVersion.id.desc()).all()
        return [
            {
                "id": r.id,
                "source_url": r.source_url,
                "extracted_at": r.extracted_at.isoformat(),
                "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None,
            }
            for r in rows
        ]


@router.post("/api/admin/brand/rollback/{version_id}")
def post_rollback(version_id: int) -> dict:
    _require_admin_enabled()
    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        if v is None or v.confirmed_at is None:
            raise HTTPException(status_code=404, detail="version not found or not confirmed")
        brand = s.get(InstitutionBrand, 1)
        if brand is None:
            raise HTTPException(status_code=409, detail="no active brand to roll back from")
        brand.active_version_id = version_id
        s.commit()
        record_event("brand.kit_rolled_back", event_data={"version_id": version_id})
        return {"active_version_id": version_id}
```

- [ ] **Step 3: Run tests**

```bash
make test ARGS='tests/branding/test_rollback.py -v'
```
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add src/web/brand_routes.py tests/branding/test_rollback.py
git commit -m "feat(api): list versions + rollback endpoints"
```

---

### Task 16: Drift check Make target + OPEN markers

**Files:**
- Create: `scripts/verify_brand_current.py`
- Modify: `Makefile`
- Modify: `src/web/brand_routes.py` (add OPEN-B1 comment)
- Modify: `src/branding/extractor.py` (add OPEN-B2, OPEN-B3 comments)

- [ ] **Step 1: Write the drift script**

Create `scripts/verify_brand_current.py`:

```python
#!/usr/bin/env python
"""Re-run extraction against the active kit's source_url and report drift.

Never failing per spec §refresh policy — informational only. Writes
brand.drift_detected to audit_events; exits 0 either way."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from audit.log import record_event
from branding.pipeline import extract_and_score
from db.models import BrandKitVersion, InstitutionBrand
from db.session import SessionLocal


def main() -> int:
    with SessionLocal() as s:
        brand = s.get(InstitutionBrand, 1)
        if brand is None or brand.active_version_id is None:
            print("No active brand kit — nothing to verify.")
            return 0
        active = s.get(BrandKitVersion, brand.active_version_id)
        source = active.source_url
        active_kit = active.applied_kit

    new_version_id = extract_and_score(source)
    with SessionLocal() as s:
        new_v = s.get(BrandKitVersion, new_version_id)
        drift_keys = [
            k for k in ("primary", "secondary", "accent", "heading_font", "body_font", "radius_px")
            if active_kit.get(k) != new_v.applied_kit.get(k)
        ]
    record_event(
        "brand.drift_detected" if drift_keys else "brand.drift_check_clean",
        event_data={
            "source_url": source,
            "drift_keys": drift_keys,
            "candidate_version_id": new_version_id,
        },
    )
    print(json.dumps({"drift_keys": drift_keys, "candidate_version_id": new_version_id}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Add Make target**

Append to `Makefile`:

```makefile
verify-brand-current:
	PYTHONPATH=src .venv/bin/python scripts/verify_brand_current.py
```

- [ ] **Step 3: Add OPEN markers**

At the top of `src/web/brand_routes.py`, after the docstring, add:

```python
# OPEN-B1: replace BRAND_ADMIN_ENABLED env-flag gating with real RBAC once
# auth lands (no auth in codebase yet — single-analyst-per-deploy assumed).
```

At the top of `src/branding/extractor.py`, add:

```python
# OPEN-B2: brand-guidelines PDF parsing currently falls through to the
# existing PDF parsing infra. A dedicated SOP-style prompt would lift
# extraction quality.
# OPEN-B3: non-Latin / RTL institutional sites may need self-hosted
# typography this extractor does not yet vet.
```

- [ ] **Step 4: Commit**

```bash
git add scripts/verify_brand_current.py Makefile src/web/brand_routes.py src/branding/extractor.py
git commit -m "feat(branding): make verify-brand-current + OPEN markers

Drift check is informational only — never failing, audit-logged.
OPEN-B1/B2/B3 markers track unresolved dependencies per spec."
```

---

### Task 17: End-to-end smoke verification

**Files:** none (verification only)

- [ ] **Step 1: Full backend test suite**

```bash
make test
```
Expected: all tests pass (existing + new branding tests).

- [ ] **Step 2: Full frontend typecheck**

```bash
cd frontend && npm run typecheck
```
Expected: PASS.

- [ ] **Step 3: Three real-URL smoke runs**

Boot the stack:
```bash
BRAND_ADMIN_ENABLED=true make dev
# in another terminal:
cd frontend && npm run dev
```

For each of these URLs, navigate to `http://localhost:5173/admin/brand`, run the wizard end-to-end (URL → extract → confirm tokens → preview → confirm):
1. `https://example.com` — minimal site, sanity baseline.
2. `https://www.mit.edu` — modern sans, deep red.
3. `https://www.mayoclinic.org` — corporate blue, serif headings.

For each, confirm:
- The wizard finishes without errors.
- The activated kit visibly themes the Dashboard and StudyPage.
- An `audit_events` row exists per stage (`brand.extract_started`,
  `brand.extract_completed`, `brand.kit_confirmed`) for the run.
- `make verify-brand-current` exits 0 immediately after confirming.

- [ ] **Step 4: Rollback sanity**

Hit `POST /api/admin/brand/rollback/{prior_version_id}` (use `GET /api/admin/brand/versions` to find a prior id). Confirm the chrome reverts on next browser refresh.

- [ ] **Step 5: Final commit (no-op if nothing changed)**

If any tweaks were necessary during smoke testing, commit them:
```bash
git status
# review and commit any fixes with a focused message
```

---

## Done

Phase 4 ends with a working, audit-logged, AA-strict adaptive branding subsystem. The plan touches no regulatory corpus, no determination engine, no jurisdictional prompts — it lands cleanly alongside R2.
