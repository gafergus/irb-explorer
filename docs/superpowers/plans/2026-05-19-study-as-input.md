# Study as Input — v0.3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the single-file `Submission` intake with a top-level `Study` entity that owns multiple `Submissions`, each owning multiple `Documents`. Add the 7-review-type taxonomy, expand `Document.kind` to 13 values, ship the SME-owned document-requirements matrix, and rename "Adverse Event" → "RNI."

**Architecture:** Three-tier model (`studies` → `submissions` → `documents`). Draft Studies persist in `draft` status; "Submit for review" promotes them to `active` and flips Stage 1 → Stage 2. Stage logic remains per-Submission (unchanged); only the entry surface and dashboard list move to the Study level. Document-requirements matrix lands as a corpus YAML file consumed at Stage 4 in R5 (deferred).

**Tech Stack:** Python 3.12 · SQLAlchemy 2 · Pydantic v2 · FastAPI · Alembic · SQLite (dev) · pytest · React 18 · TypeScript · Vite · TanStack Query · shadcn/ui · openapi-typescript.

**Spec:** `docs/superpowers/specs/2026-05-19-study-as-input-design.md`.

---

## File Structure

**Backend (created):**
- `src/api/studies.py` — new FastAPI router for `/api/studies` endpoints.
- `src/triage/__init__.py` — module init.
- `src/triage/document_requirements.py` — YAML loader stub.
- `corpus/document_requirements.yaml` — SME-owned 7×12 requirement matrix.
- `alembic/versions/0006_studies.py` — schema migration with backfill.

**Backend (modified):**
- `src/db/models.py` — add `Study`, `StudyStatus`, `SubmissionKind`; widen `DocumentKind`; add columns to `Submission`.
- `src/api/schemas.py` — add `StudyCreate`, `StudyCreated`, `StudySummary`, `StudyDetail`, `StudyPatch`, `SubmissionOut`.
- `src/api/submissions.py` — trim to GET-only (`POST /api/submissions` removed; list endpoint removed).
- `src/api/__init__.py` — register `studies` router.
- `src/app.py` — wire studies router.
- `src/ingest/upload.py` — `attach_document` continues to target a `Submission`; no changes expected but verified.

**Backend (new tests):**
- `tests/db/test_study_model.py`
- `tests/api/test_studies_api.py`
- `tests/api/test_submission_compat.py`
- `tests/alembic/test_0006_backfill.py`
- `tests/triage/test_document_requirements.py`
- `tests/__init__.py`, `tests/triage/__init__.py`, `tests/alembic/__init__.py` (as needed)

**Evals (new — SME-reviewable):**
- `evals/README.md` — explains the eval framework + how to run it
- `evals/document_requirements/cases.yaml` — SME-readable matrix cases
- `evals/document_requirements/run.py` — runner: walks cases, prints pass/fail report
- `tests/evals/test_document_requirements_eval.py` — pytest wrapper for CI

**Frontend (created):**
- `frontend/src/pages/NewStudyPage.tsx`
- `frontend/src/pages/StudyPage.tsx`
- `frontend/src/components/DocumentsPanel.tsx`
- `frontend/src/hooks/useStudies.ts`

**Frontend (modified):**
- `frontend/src/api/types.gen.ts` — regenerated from openapi.
- `frontend/src/App.tsx` — routes updated.
- `frontend/src/pages/DashboardPage.tsx` — rewritten as Studies list.

**Frontend (deleted):**
- `frontend/src/pages/SubmissionPage.tsx`
- `frontend/src/components/IntakePanel.tsx` (replaced by DocumentsPanel inside StudyPage)
- `frontend/src/hooks/useSubmissions.ts` (replaced by useStudies)

**Dev DB:**
- `irb_explorer.db` — deleted before migration runs.

---

## Task 0: Branch & dev DB prep

**Files:**
- Modify: (none — preparation only)

- [ ] **Step 1: Create a working branch and confirm clean tree**

```bash
git status
git checkout -b feat/v0.3-study-as-input
```

Expected: clean working tree before checkout; new branch active afterward.

- [ ] **Step 2: Delete the dev DB so the new migration can build from scratch**

```bash
rm -f irb_explorer.db
ls irb_explorer.db 2>&1
```

Expected: `ls: irb_explorer.db: No such file or directory`.

- [ ] **Step 3: Confirm existing test suite is green before changes**

```bash
.venv/bin/pytest -q
```

Expected: all 26 tests pass. If any fail, **stop** and resolve before proceeding — a failure here means the base is broken, not the changes.

- [ ] **Step 4: Commit a checkpoint**

```bash
git add -A
git commit --allow-empty -m "chore: branch baseline for v0.3 Study layer"
```

---

## Task 1: Widen `DocumentKind` enum + new vocab enums

**Files:**
- Modify: `src/db/models.py`
- Test: `tests/db/test_study_model.py`

- [ ] **Step 1: Create the failing test file**

Create `tests/db/__init__.py` if it doesn't exist (empty file), then create `tests/db/test_study_model.py`:

```python
"""Schema + model tests for the v0.3 Study layer."""
from __future__ import annotations

import pytest

from db.models import DocumentKind, StudyStatus, SubmissionKind


def test_document_kind_has_thirteen_values() -> None:
    expected = {
        "complete_application",
        "protocol",
        "consent",
        "hipaa_auth",
        "ib_drug_label",
        "ifu_user_manual",
        "fda_510k_pma_order",
        "fda_ind_ide_letter",
        "pharmacy_manual",
        "lab_manual",
        "survey",
        "recruitment_material",
        "other",
    }
    assert {k.value for k in DocumentKind} == expected


def test_study_status_values() -> None:
    assert {s.value for s in StudyStatus} == {"draft", "active", "closed"}


def test_submission_kind_values() -> None:
    assert {s.value for s in SubmissionKind} == {
        "initial",
        "modification",
        "continuing_review",
        "rni",
    }
```

- [ ] **Step 2: Run the test and verify it fails**

```bash
.venv/bin/pytest tests/db/test_study_model.py -v
```

Expected: ImportError on `StudyStatus`, `SubmissionKind`; `DocumentKind` test fails because current values are `{protocol, application, attachment}`.

- [ ] **Step 3: Update `src/db/models.py` enums**

In `src/db/models.py`, replace the `DocumentKind` block (lines 17-20) and add the two new enums. Find:

```python
class DocumentKind(StrEnum):
    PROTOCOL = "protocol"
    APPLICATION = "application"
    ATTACHMENT = "attachment"
```

Replace with:

```python
class DocumentKind(StrEnum):
    COMPLETE_APPLICATION = "complete_application"
    PROTOCOL = "protocol"
    CONSENT = "consent"
    HIPAA_AUTH = "hipaa_auth"
    IB_DRUG_LABEL = "ib_drug_label"
    IFU_USER_MANUAL = "ifu_user_manual"
    FDA_510K_PMA_ORDER = "fda_510k_pma_order"
    FDA_IND_IDE_LETTER = "fda_ind_ide_letter"
    PHARMACY_MANUAL = "pharmacy_manual"
    LAB_MANUAL = "lab_manual"
    SURVEY = "survey"
    RECRUITMENT_MATERIAL = "recruitment_material"
    OTHER = "other"


class StudyStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    CLOSED = "closed"


class SubmissionKind(StrEnum):
    INITIAL = "initial"
    MODIFICATION = "modification"
    CONTINUING_REVIEW = "continuing_review"
    RNI = "rni"
```

- [ ] **Step 4: Run test, verify pass**

```bash
.venv/bin/pytest tests/db/test_study_model.py -v
```

Expected: 3 tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/db/models.py tests/db/test_study_model.py tests/db/__init__.py
git commit -m "feat(db): widen DocumentKind to 13 values, add StudyStatus + SubmissionKind enums"
```

---

## Task 2: Add `Study` SQLAlchemy model

**Files:**
- Modify: `src/db/models.py`
- Test: `tests/db/test_study_model.py`

- [ ] **Step 1: Append failing tests to `tests/db/test_study_model.py`**

```python
from datetime import datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from db.models import Base, Study


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def test_study_persists_and_reloads() -> None:
    s = _session()
    study = Study(title="My Trial", pi_name="Dr. Smith", description="Phase II")
    s.add(study)
    s.commit()

    loaded = s.query(Study).one()
    assert loaded.title == "My Trial"
    assert loaded.pi_name == "Dr. Smith"
    assert loaded.description == "Phase II"
    assert loaded.status == "draft"
    assert isinstance(loaded.created_at, datetime)
    assert isinstance(loaded.updated_at, datetime)
    assert loaded.id  # uuid populated


def test_study_status_defaults_to_draft() -> None:
    s = _session()
    study = Study(title="t", pi_name="p")
    s.add(study)
    s.commit()
    assert s.query(Study).one().status == "draft"
```

- [ ] **Step 2: Run tests, verify fail**

```bash
.venv/bin/pytest tests/db/test_study_model.py -v
```

Expected: `ImportError: cannot import name 'Study'`.

- [ ] **Step 3: Add `Study` model to `src/db/models.py`**

Insert after the `STAGE_ORDER` declaration (around line 76), before the `Submission` class:

```python
class Study(Base):
    __tablename__ = "studies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    pi_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default=StudyStatus.DRAFT, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    submissions: Mapped[list["Submission"]] = relationship(
        back_populates="study", cascade="all, delete-orphan"
    )
```

- [ ] **Step 4: Run tests, verify pass**

```bash
.venv/bin/pytest tests/db/test_study_model.py -v
```

Expected: 5 tests pass (3 enum + 2 model).

- [ ] **Step 5: Commit**

```bash
git add src/db/models.py tests/db/test_study_model.py
git commit -m "feat(db): add Study SQLAlchemy model"
```

---

## Task 3: Add new columns to `Submission` model

**Files:**
- Modify: `src/db/models.py`
- Test: `tests/db/test_study_model.py`

- [ ] **Step 1: Append failing test**

Add to `tests/db/test_study_model.py`:

```python
from db.models import Submission


def test_submission_links_to_study() -> None:
    s = _session()
    study = Study(title="t", pi_name="p")
    s.add(study)
    s.flush()
    sub = Submission(study_id=study.id, kind="initial")
    s.add(sub)
    s.commit()

    loaded_sub = s.query(Submission).one()
    assert loaded_sub.study_id == study.id
    assert loaded_sub.kind == "initial"
    assert loaded_sub.parent_submission_id is None
    assert loaded_sub.submitted_at is None
    # back-ref
    assert loaded_sub.study.id == study.id
    assert study.submissions[0].id == loaded_sub.id


def test_submission_kind_defaults_to_initial() -> None:
    s = _session()
    study = Study(title="t", pi_name="p")
    s.add(study)
    s.flush()
    sub = Submission(study_id=study.id)
    s.add(sub)
    s.commit()
    assert s.query(Submission).one().kind == "initial"
```

- [ ] **Step 2: Run, verify fail**

```bash
.venv/bin/pytest tests/db/test_study_model.py -v
```

Expected: `TypeError: 'study_id' is an invalid keyword argument for Submission`, or the new attributes don't exist.

- [ ] **Step 3: Update `Submission` class in `src/db/models.py`**

Locate the existing `Submission` class. Replace its body so it reads:

```python
class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    study_id: Mapped[str] = mapped_column(
        ForeignKey("studies.id"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(
        String(24), default=SubmissionKind.INITIAL, nullable=False
    )
    parent_submission_id: Mapped[str | None] = mapped_column(
        ForeignKey("submissions.id"), nullable=True, index=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    analyst_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=SubmissionStatus.UPLOADED)
    triage_classification: Mapped[str | None] = mapped_column(String(32), nullable=True)
    triage_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    corpus_version: Mapped[str | None] = mapped_column(String(32), nullable=True)

    study: Mapped["Study"] = relationship(back_populates="submissions")
    documents: Mapped[list["Document"]] = relationship(
        back_populates="submission", cascade="all, delete-orphan"
    )
```

- [ ] **Step 4: Run tests, verify pass**

```bash
.venv/bin/pytest tests/db/test_study_model.py -v
```

Expected: 7 tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/db/models.py tests/db/test_study_model.py
git commit -m "feat(db): wire Submission to Study with kind + parent_submission_id + submitted_at"
```

---

## Task 4: Alembic migration `0006_studies.py`

**Files:**
- Create: `alembic/versions/0006_studies.py`
- Test: `tests/alembic/test_0006_backfill.py`

- [ ] **Step 1: Inspect the latest existing migration to get `down_revision`**

```bash
ls alembic/versions/ | sort | tail -3
.venv/bin/python -c "
from alembic.script import ScriptDirectory
from alembic.config import Config
cfg = Config('alembic.ini')
sd = ScriptDirectory.from_config(cfg)
print('head:', sd.get_current_head())
"
```

Expected output prints the revision id of `0005_submission_stages.py` — note it as `<DOWN_REV>` for the next step.

- [ ] **Step 2: Create the failing test scaffold**

Create `tests/alembic/__init__.py` (empty) if missing, then `tests/alembic/test_0006_backfill.py`:

```python
"""Smoke test for the 0006 backfill migration."""
from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text


def _run_alembic(db_url: str, target: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    subprocess.run(
        ["alembic", "upgrade", target],
        check=True,
        env=env,
        cwd=Path(__file__).resolve().parent.parent.parent,
    )


def test_backfill_upgrades_existing_submission_to_a_study(tmp_path: Path) -> None:
    db_file = tmp_path / "migrate.db"
    db_url = f"sqlite:///{db_file}"

    # Step the schema to revision 0005 (pre-Study)
    _run_alembic(db_url, "0005")

    # Insert a legacy submission + document so the backfill has something to upgrade
    engine = create_engine(db_url)
    sub_id = str(uuid.uuid4())
    doc_id = str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO submissions (id, created_at, status) "
                "VALUES (:id, '2024-01-01T00:00:00', 'uploaded')"
            ),
            {"id": sub_id},
        )
        conn.execute(
            text(
                "INSERT INTO documents (id, submission_id, kind, filename, "
                "original_path, parse_status, deid_status, created_at) "
                "VALUES (:id, :sid, 'application', 'app.pdf', '/tmp/app.pdf', "
                "'pending', 'pending', '2024-01-01T00:00:00')"
            ),
            {"id": doc_id, "sid": sub_id},
        )

    # Upgrade to head (0006)
    _run_alembic(db_url, "head")

    # Verify a Study row was created and linked
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT s.id, s.title, s.pi_name, s.status, sub.study_id, sub.kind, "
            "sub.submitted_at FROM submissions sub "
            "JOIN studies s ON s.id = sub.study_id WHERE sub.id = :sid"
        ), {"sid": sub_id}).fetchall()

    assert len(rows) == 1
    row = rows[0]
    assert row.title == "(untitled)"
    assert row.pi_name == "(unknown)"
    assert row.status == "active"
    assert row.kind == "initial"
    assert row.submitted_at is not None  # backfilled from created_at

    # And the document kind was renamed
    with engine.connect() as conn:
        kind = conn.execute(
            text("SELECT kind FROM documents WHERE id = :id"), {"id": doc_id}
        ).scalar()
    assert kind == "complete_application"
```

- [ ] **Step 3: Run the test and verify it fails**

```bash
.venv/bin/pytest tests/alembic/test_0006_backfill.py -v
```

Expected: alembic upgrade to "head" fails because 0006 doesn't exist.

- [ ] **Step 4: Write the migration**

Create `alembic/versions/0006_studies.py`. Replace `<DOWN_REV>` with the revision id from Step 1:

```python
"""v0.3: Study layer + multi-doc intake + widened document kinds.

Revision ID: 0006
Revises: <DOWN_REV>
Create Date: 2026-05-19
"""
from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op

# revision identifiers
revision = "0006"
down_revision = "<DOWN_REV>"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Create studies
    op.create_table(
        "studies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("pi_name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    # 2. Add new columns to submissions (study_id nullable first, then backfill,
    #    then enforce NOT NULL via batch_op)
    with op.batch_alter_table("submissions") as batch:
        batch.add_column(sa.Column("study_id", sa.String(36), nullable=True))
        batch.add_column(
            sa.Column(
                "kind", sa.String(24), nullable=False, server_default="initial"
            )
        )
        batch.add_column(sa.Column("parent_submission_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("submitted_at", sa.DateTime(), nullable=True))

    # 3. Backfill: one Study per existing Submission
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, created_at FROM submissions")).fetchall()
    for row in rows:
        study_id = str(uuid.uuid4())
        created_at = row.created_at or datetime.utcnow().isoformat()
        conn.execute(
            sa.text(
                "INSERT INTO studies (id, title, pi_name, description, status, "
                "created_at, updated_at) VALUES (:id, '(untitled)', '(unknown)', "
                "NULL, 'active', :ca, :ca)"
            ),
            {"id": study_id, "ca": created_at},
        )
        conn.execute(
            sa.text(
                "UPDATE submissions SET study_id = :sid, kind = 'initial', "
                "submitted_at = :sa WHERE id = :id"
            ),
            {"sid": study_id, "sa": created_at, "id": row.id},
        )

    # 4. Rename document kinds (application -> complete_application,
    #    attachment -> other)
    conn.execute(
        sa.text(
            "UPDATE documents SET kind = 'complete_application' "
            "WHERE kind = 'application'"
        )
    )
    conn.execute(
        sa.text("UPDATE documents SET kind = 'other' WHERE kind = 'attachment'")
    )

    # 5. Lock down: study_id NOT NULL + FK + index
    with op.batch_alter_table("submissions") as batch:
        batch.alter_column("study_id", nullable=False)
        batch.create_foreign_key(
            "fk_submissions_study_id", "studies", ["study_id"], ["id"]
        )
        batch.create_foreign_key(
            "fk_submissions_parent_submission_id",
            "submissions",
            ["parent_submission_id"],
            ["id"],
        )
        batch.create_index("ix_submissions_study_id", ["study_id"])
        batch.create_index(
            "ix_submissions_parent_submission_id", ["parent_submission_id"]
        )


def downgrade() -> None:
    # Reverse document kind renames (lossy on broadened kinds)
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE documents SET kind = 'application' "
            "WHERE kind = 'complete_application'"
        )
    )
    conn.execute(
        sa.text(
            "UPDATE documents SET kind = 'attachment' WHERE kind NOT IN "
            "('protocol', 'application')"
        )
    )

    with op.batch_alter_table("submissions") as batch:
        batch.drop_index("ix_submissions_parent_submission_id")
        batch.drop_index("ix_submissions_study_id")
        batch.drop_constraint(
            "fk_submissions_parent_submission_id", type_="foreignkey"
        )
        batch.drop_constraint("fk_submissions_study_id", type_="foreignkey")
        batch.drop_column("submitted_at")
        batch.drop_column("parent_submission_id")
        batch.drop_column("kind")
        batch.drop_column("study_id")

    op.drop_table("studies")
```

- [ ] **Step 5: Run the test again**

```bash
.venv/bin/pytest tests/alembic/test_0006_backfill.py -v
```

Expected: PASS.

- [ ] **Step 6: Apply migration to dev DB to confirm it runs end-to-end**

```bash
.venv/bin/alembic upgrade head
.venv/bin/python -c "
import sqlite3
c = sqlite3.connect('irb_explorer.db')
print('tables:', [r[0] for r in c.execute('SELECT name FROM sqlite_master WHERE type=\"table\"').fetchall()])
print('studies cols:', [r[1] for r in c.execute('PRAGMA table_info(studies)').fetchall()])
print('submissions cols:', [r[1] for r in c.execute('PRAGMA table_info(submissions)').fetchall()])
"
```

Expected: `studies` is in tables list; `studies` cols include `id, title, pi_name, description, status, created_at, updated_at`; `submissions` cols include `study_id, kind, parent_submission_id, submitted_at`.

- [ ] **Step 7: Commit**

```bash
git add alembic/versions/0006_studies.py tests/alembic/test_0006_backfill.py tests/alembic/__init__.py
git commit -m "feat(db): alembic migration 0006 — studies table + backfill + doc kind rename"
```

---

## Task 5: Document requirements YAML + loader

**Files:**
- Create: `corpus/document_requirements.yaml`
- Create: `src/triage/__init__.py`
- Create: `src/triage/document_requirements.py`
- Test: `tests/triage/test_document_requirements.py`

- [ ] **Step 1: Create the failing test**

Create `tests/triage/__init__.py` (empty) and `tests/triage/test_document_requirements.py`:

```python
"""Tests for the document requirements matrix loader."""
from __future__ import annotations

import pytest

from triage.document_requirements import REVIEW_TYPES, DOCUMENT_KINDS, load_requirements


def test_loader_returns_seven_review_types() -> None:
    data = load_requirements()
    assert set(data.keys()) == set(REVIEW_TYPES)


def test_each_review_type_has_all_twelve_document_kinds() -> None:
    data = load_requirements()
    for review_type, row in data.items():
        assert set(row.keys()) == set(DOCUMENT_KINDS), (
            f"{review_type} is missing/has extra kinds: {set(row.keys()) ^ set(DOCUMENT_KINDS)}"
        )


def test_all_values_are_ymn() -> None:
    data = load_requirements()
    for review_type, row in data.items():
        for kind, value in row.items():
            assert value in ("Y", "M", "N"), (
                f"{review_type}.{kind} = {value!r}, expected Y/M/N"
            )


def test_exempt_complete_application_is_required() -> None:
    """Sanity check vs. the xlsx: Complete App is Y for every review type."""
    data = load_requirements()
    for review_type in REVIEW_TYPES:
        assert data[review_type]["complete_application"] == "Y", (
            f"complete_application should be Y for {review_type}"
        )
```

- [ ] **Step 2: Run, verify fail**

```bash
.venv/bin/pytest tests/triage/test_document_requirements.py -v
```

Expected: `ModuleNotFoundError: No module named 'triage'`.

- [ ] **Step 3: Create the loader module**

Create `src/triage/__init__.py` (empty).

Create `src/triage/document_requirements.py`:

```python
"""Loader for corpus/document_requirements.yaml.

The matrix is SME-owned content (same governance as
corpus/check_to_section.yaml). Stage 4 will consume this in R5.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml

Requirement = Literal["Y", "M", "N"]

REVIEW_TYPES: tuple[str, ...] = (
    "exempt",
    "expedited_other",
    "expedited_drug",
    "expedited_device",
    "convened_other",
    "convened_drug",
    "convened_device",
)

DOCUMENT_KINDS: tuple[str, ...] = (
    "complete_application",
    "protocol",
    "consent",
    "hipaa_auth",
    "ib_drug_label",
    "ifu_user_manual",
    "fda_510k_pma_order",
    "fda_ind_ide_letter",
    "pharmacy_manual",
    "lab_manual",
    "survey",
    "recruitment_material",
)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_YAML_PATH = _REPO_ROOT / "corpus" / "document_requirements.yaml"


def load_requirements() -> dict[str, dict[str, Requirement]]:
    if not _YAML_PATH.exists():
        raise FileNotFoundError(
            f"document requirements file not found at {_YAML_PATH}"
        )
    with _YAML_PATH.open() as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(
            f"expected mapping at top level of {_YAML_PATH}, got {type(data).__name__}"
        )
    return data
```

- [ ] **Step 4: Create the YAML file**

Create `corpus/document_requirements.yaml` (full matrix per spec §4.3):

```yaml
# Source: SME spreadsheet ("document requirments.xlsx"), v0.3.
# Y = required for this review type
# M = conditional / "maybe" — required if applicable
# N = not applicable / not required

exempt:
  complete_application: Y
  protocol: M
  consent: M
  hipaa_auth: M
  ib_drug_label: N
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: N
  pharmacy_manual: N
  lab_manual: N
  survey: M
  recruitment_material: M

expedited_other:
  complete_application: Y
  protocol: Y
  consent: M
  hipaa_auth: M
  ib_drug_label: N
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: N
  pharmacy_manual: N
  lab_manual: M
  survey: M
  recruitment_material: M

expedited_drug:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: Y
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: N
  pharmacy_manual: M
  lab_manual: M
  survey: M
  recruitment_material: M

expedited_device:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: N
  ifu_user_manual: Y
  fda_510k_pma_order: Y
  fda_ind_ide_letter: N
  pharmacy_manual: N
  lab_manual: M
  survey: M
  recruitment_material: M

convened_drug:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: Y
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: M
  pharmacy_manual: M
  lab_manual: M
  survey: M
  recruitment_material: M

convened_device:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: N
  ifu_user_manual: Y
  fda_510k_pma_order: M
  fda_ind_ide_letter: M
  pharmacy_manual: M
  lab_manual: M
  survey: M
  recruitment_material: M

convened_other:
  complete_application: Y
  protocol: Y
  consent: Y
  hipaa_auth: Y
  ib_drug_label: N
  ifu_user_manual: N
  fda_510k_pma_order: N
  fda_ind_ide_letter: N
  pharmacy_manual: N
  lab_manual: M
  survey: M
  recruitment_material: M
```

- [ ] **Step 5: Run tests, verify pass**

```bash
.venv/bin/pytest tests/triage/test_document_requirements.py -v
```

Expected: 4 tests pass.

- [ ] **Step 6: Commit**

```bash
git add corpus/document_requirements.yaml src/triage/__init__.py src/triage/document_requirements.py tests/triage/__init__.py tests/triage/test_document_requirements.py
git commit -m "feat(corpus): document requirements matrix + loader (v0.3)"
```

---

## Task 5b: SME-reviewable evals for the requirements matrix

This is the **eval-driven** layer. Cases are written as YAML the SME can read and amend without touching Python; a runner walks them; a pytest wrapper makes the same cases CI-gated.

The evaluator simulates the Stage 4 required-documents check (R5) against the v0.3 matrix. The check itself doesn't ship until R5, but the **shape** is: given a `review_type` and a set of attached `kinds`, output (a) missing kinds where matrix is `Y` (severity: major), (b) missing kinds where matrix is `M` (severity: minor/advisory), (c) satisfied kinds. We can write this small evaluator now and exercise the matrix end-to-end before Stage 4 logic ships.

**Files:**
- Create: `evals/README.md`
- Create: `evals/__init__.py`
- Create: `evals/document_requirements/__init__.py`
- Create: `evals/document_requirements/evaluator.py`
- Create: `evals/document_requirements/cases.yaml`
- Create: `evals/document_requirements/run.py`
- Create: `tests/evals/__init__.py`
- Create: `tests/evals/test_document_requirements_eval.py`

- [ ] **Step 1: Write the evaluator + cases test together (TDD)**

Create `tests/evals/__init__.py` (empty), then `tests/evals/test_document_requirements_eval.py`:

```python
"""Pytest wrapper that runs the SME-reviewable eval cases."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from evals.document_requirements.evaluator import evaluate


CASES_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "evals"
    / "document_requirements"
    / "cases.yaml"
)


def _load_cases() -> list[dict]:
    with CASES_PATH.open() as f:
        return yaml.safe_load(f)


@pytest.mark.parametrize("case", _load_cases(), ids=lambda c: c["id"])
def test_case_matches_expected(case: dict) -> None:
    result = evaluate(case["review_type"], case["attached_kinds"])
    assert sorted(result["missing_required"]) == sorted(
        case["expected_missing_required"]
    ), (
        f"[{case['id']}] missing_required mismatch:\n"
        f"  got: {sorted(result['missing_required'])}\n"
        f"  expected: {sorted(case['expected_missing_required'])}"
    )
    assert sorted(result["missing_conditional"]) == sorted(
        case["expected_missing_conditional"]
    ), (
        f"[{case['id']}] missing_conditional mismatch:\n"
        f"  got: {sorted(result['missing_conditional'])}\n"
        f"  expected: {sorted(case['expected_missing_conditional'])}"
    )
    assert sorted(result["satisfied"]) == sorted(case["expected_satisfied"]), (
        f"[{case['id']}] satisfied mismatch:\n"
        f"  got: {sorted(result['satisfied'])}\n"
        f"  expected: {sorted(case['expected_satisfied'])}"
    )
```

- [ ] **Step 2: Run, verify fail**

```bash
.venv/bin/pytest tests/evals/test_document_requirements_eval.py -v
```

Expected: `ModuleNotFoundError: No module named 'evals'`.

- [ ] **Step 3: Create the evaluator module**

Create `evals/__init__.py` (empty) and `evals/document_requirements/__init__.py` (empty).

Create `evals/document_requirements/evaluator.py`:

```python
"""Stage-4-shaped evaluator for the document requirements matrix.

Given a review_type and a set of attached document kinds, return:
- missing_required: kinds with matrix value Y not present (severity major)
- missing_conditional: kinds with matrix value M not present (severity minor)
- satisfied: kinds present whose matrix value is Y or M
- not_applicable: kinds with matrix value N (always — informational)

This shape is what the Stage 4 required-documents check (R5) will produce.
"""
from __future__ import annotations

from typing import TypedDict

from triage.document_requirements import (
    DOCUMENT_KINDS,
    REVIEW_TYPES,
    load_requirements,
)


class EvalResult(TypedDict):
    missing_required: list[str]
    missing_conditional: list[str]
    satisfied: list[str]
    not_applicable: list[str]


def evaluate(review_type: str, attached_kinds: list[str]) -> EvalResult:
    if review_type not in REVIEW_TYPES:
        raise ValueError(
            f"unknown review_type {review_type!r}; "
            f"expected one of {REVIEW_TYPES}"
        )
    unknown_kinds = set(attached_kinds) - set(DOCUMENT_KINDS) - {"other"}
    if unknown_kinds:
        raise ValueError(f"unknown document kinds: {sorted(unknown_kinds)}")

    matrix = load_requirements()[review_type]
    attached_set = set(attached_kinds)

    missing_required: list[str] = []
    missing_conditional: list[str] = []
    satisfied: list[str] = []
    not_applicable: list[str] = []

    for kind in DOCUMENT_KINDS:
        requirement = matrix[kind]
        present = kind in attached_set
        if requirement == "Y":
            (satisfied if present else missing_required).append(kind)
        elif requirement == "M":
            (satisfied if present else missing_conditional).append(kind)
        else:  # N
            not_applicable.append(kind)

    return {
        "missing_required": missing_required,
        "missing_conditional": missing_conditional,
        "satisfied": satisfied,
        "not_applicable": not_applicable,
    }
```

- [ ] **Step 4: Create the SME-reviewable cases**

Create `evals/document_requirements/cases.yaml`:

```yaml
# SME-reviewable eval cases for the v0.3 document requirements matrix.
#
# Each case is a hypothetical study + review type + attached document set.
# The SME can read the description (plain English), confirm the expected
# outcome makes domain sense, and amend if needed. The runner + the pytest
# CI gate both consume this file.
#
# Schema:
#   id                          — stable, slug-style identifier
#   description                 — plain-English narrative (SME-reviewed)
#   review_type                 — one of the 7 v0.3 types
#   attached_kinds              — kinds actually attached to the study
#   expected_missing_required   — kinds where matrix says Y but absent (major)
#   expected_missing_conditional — kinds where matrix says M but absent (minor)
#   expected_satisfied          — kinds attached AND matrix says Y or M
#
# Add new cases freely; the parametrize wrapper will exercise them all.

- id: exempt_minimal
  description: >
    Exempt research with only the complete application attached. Per the
    matrix, complete_application is Y for exempt; protocol, consent,
    hipaa_auth, survey, recruitment_material are all M. Expected outcome:
    no major findings; five minor advisories.
  review_type: exempt
  attached_kinds: [complete_application]
  expected_missing_required: []
  expected_missing_conditional:
    - protocol
    - consent
    - hipaa_auth
    - survey
    - recruitment_material
  expected_satisfied: [complete_application]

- id: exempt_missing_application
  description: >
    Exempt research that's missing the complete application — the only Y
    requirement for exempt review. Expected: one major finding
    (complete_application missing), five minor advisories.
  review_type: exempt
  attached_kinds: []
  expected_missing_required: [complete_application]
  expected_missing_conditional:
    - protocol
    - consent
    - hipaa_auth
    - survey
    - recruitment_material
  expected_satisfied: []

- id: expedited_other_complete
  description: >
    Expedited Other (chart review) submission with the required packet:
    complete application + protocol. Consent + HIPAA are M (the chart
    review may not need consent). Expected: zero major, four minor
    advisories.
  review_type: expedited_other
  attached_kinds: [complete_application, protocol]
  expected_missing_required: []
  expected_missing_conditional:
    - consent
    - hipaa_auth
    - lab_manual
    - survey
    - recruitment_material
  expected_satisfied: [complete_application, protocol]

- id: expedited_drug_missing_ib
  description: >
    Expedited Drug submission missing the IB/Drug Label — which is Y for
    drug studies. Expected: one major finding (ib_drug_label),
    four minor advisories.
  review_type: expedited_drug
  attached_kinds: [complete_application, protocol, consent, hipaa_auth]
  expected_missing_required: [ib_drug_label]
  expected_missing_conditional:
    - pharmacy_manual
    - lab_manual
    - survey
    - recruitment_material
  expected_satisfied: [complete_application, protocol, consent, hipaa_auth]

- id: expedited_device_full_packet
  description: >
    Expedited Device submission with the required documents — complete
    app, protocol, consent, HIPAA, IFU/user manual, and 510(k)/PMA.
    Expected: zero major, three minor advisories.
  review_type: expedited_device
  attached_kinds:
    - complete_application
    - protocol
    - consent
    - hipaa_auth
    - ifu_user_manual
    - fda_510k_pma_order
  expected_missing_required: []
  expected_missing_conditional:
    - lab_manual
    - survey
    - recruitment_material
  expected_satisfied:
    - complete_application
    - protocol
    - consent
    - hipaa_auth
    - ifu_user_manual
    - fda_510k_pma_order

- id: convened_drug_full_packet
  description: >
    Convened (Full Board) Drug submission with all five Y-required
    documents present. Expected: zero major findings; remaining M items
    appear as minor advisories.
  review_type: convened_drug
  attached_kinds:
    - complete_application
    - protocol
    - consent
    - hipaa_auth
    - ib_drug_label
  expected_missing_required: []
  expected_missing_conditional:
    - fda_ind_ide_letter
    - pharmacy_manual
    - lab_manual
    - survey
    - recruitment_material
  expected_satisfied:
    - complete_application
    - protocol
    - consent
    - hipaa_auth
    - ib_drug_label

- id: convened_device_missing_consent
  description: >
    Convened (Full Board) Device submission missing consent — a Y
    requirement. Expected: one major finding (consent), several minor
    advisories.
  review_type: convened_device
  attached_kinds:
    - complete_application
    - protocol
    - hipaa_auth
    - ifu_user_manual
  expected_missing_required: [consent]
  expected_missing_conditional:
    - fda_510k_pma_order
    - fda_ind_ide_letter
    - pharmacy_manual
    - lab_manual
    - survey
    - recruitment_material
  expected_satisfied:
    - complete_application
    - protocol
    - hipaa_auth
    - ifu_user_manual

- id: convened_other_full_packet
  description: >
    Convened (Full Board) Other — behavioral / non-FDA-regulated study —
    with the Y-required documents present. Expected: zero major, three
    minor advisories.
  review_type: convened_other
  attached_kinds:
    - complete_application
    - protocol
    - consent
    - hipaa_auth
  expected_missing_required: []
  expected_missing_conditional:
    - lab_manual
    - survey
    - recruitment_material
  expected_satisfied:
    - complete_application
    - protocol
    - consent
    - hipaa_auth
```

- [ ] **Step 5: Create the human-readable runner**

Create `evals/document_requirements/run.py`:

```python
"""Walk every case in cases.yaml and print a human-readable report.

Usage:
    .venv/bin/python -m evals.document_requirements.run

SMEs can run this directly to see per-case pass/fail with diff details.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

from evals.document_requirements.evaluator import evaluate

CASES_PATH = Path(__file__).resolve().parent / "cases.yaml"


def main() -> int:
    with CASES_PATH.open() as f:
        cases = yaml.safe_load(f)

    passed = 0
    failed = 0
    for case in cases:
        result = evaluate(case["review_type"], case["attached_kinds"])
        issues = []
        for field in ("missing_required", "missing_conditional", "satisfied"):
            got = sorted(result[field])
            expected = sorted(case[f"expected_{field}"])
            if got != expected:
                issues.append(f"  {field}: got={got} expected={expected}")
        if issues:
            failed += 1
            print(f"[FAIL] {case['id']}: {case['description'].strip()}")
            for line in issues:
                print(line)
        else:
            passed += 1
            print(f"[PASS] {case['id']}")
    print()
    print(f"Summary: {passed} passed, {failed} failed, {len(cases)} total")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 6: Create the README**

Create `evals/README.md`:

```markdown
# Evals

SME-reviewable test cases that exercise IRB Explorer behavior end-to-end.
Unlike unit tests under `tests/`, eval cases are YAML the SME can read
and amend without touching Python.

## Running

CI gate (same cases run as parametrized pytest):

    .venv/bin/pytest tests/evals/ -v

Human-readable report for SME review:

    .venv/bin/python -m evals.document_requirements.run

## Current eval suites

- **document_requirements** — exercises the v0.3 requirements matrix
  (`corpus/document_requirements.yaml`) against the eventual Stage 4
  required-documents check shape. Cases live in
  `evals/document_requirements/cases.yaml`.

## Adding a case

Append a new entry to the relevant `cases.yaml`. Each case is:

- `id` — short slug
- `description` — plain-English narrative the SME validates
- inputs (varies by suite)
- expected outputs

The pytest wrapper auto-parametrizes; no Python changes needed.

## Roadmap

As R3–R7 land, additional eval suites:

- `evals/jurisdictional/` — Gate A/B/C question wording + edge cases (R3)
- `evals/triage/` — 7-type classifier behavior (R4)
- `evals/findings/` — § 46.111 check outputs vs. SME ground truth (R5)
- `evals/letters/` — letter template rendering vs. golden files (R6)
```

- [ ] **Step 7: Run the pytest wrapper, verify pass**

```bash
.venv/bin/pytest tests/evals/test_document_requirements_eval.py -v
```

Expected: 8 parametrized cases pass.

- [ ] **Step 8: Run the human-readable runner**

```bash
.venv/bin/python -m evals.document_requirements.run
```

Expected: 8 PASS lines + `Summary: 8 passed, 0 failed, 8 total`. Exit code 0.

- [ ] **Step 9: Commit**

```bash
git add evals/ tests/evals/
git commit -m "feat(evals): SME-reviewable cases for document requirements matrix"
```

---

## Task 6: Pydantic schemas for Study

**Files:**
- Modify: `src/api/schemas.py`

- [ ] **Step 1: Read existing schemas to learn the patterns**

```bash
.venv/bin/python -c "
import ast, pathlib
print(pathlib.Path('src/api/schemas.py').read_text())
"
```

Expected: prints current schemas — note imports, BaseModel usage, ConfigDict patterns.

- [ ] **Step 2: Append new schemas to `src/api/schemas.py`**

At the end of the file, append:

```python
class StudyCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    pi_name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)


class StudyCreated(BaseModel):
    id: str
    title: str
    pi_name: str
    description: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    initial_submission_id: str

    model_config = ConfigDict(from_attributes=True)


class StudyPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    pi_name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)


class StudySummary(BaseModel):
    id: str
    title: str
    pi_name: str
    status: str
    document_count: int
    current_stage: str | None
    created_at: datetime
    updated_at: datetime


class SubmissionOut(BaseModel):
    id: str
    kind: str
    status: str
    submitted_at: datetime | None
    triage_classification: str | None
    corpus_version: str | None
    created_at: datetime
    documents: list[DocumentOut]
    stages: list[StageOut]

    model_config = ConfigDict(from_attributes=True)


class StudyDetail(BaseModel):
    id: str
    title: str
    pi_name: str
    description: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    submissions: list[SubmissionOut]

    model_config = ConfigDict(from_attributes=True)
```

If `ConfigDict` is not already imported at the top of the file, add:

```python
from pydantic import BaseModel, ConfigDict, Field
```

(replacing the existing `pydantic` import line — keep `BaseModel` and `Field` if those were already there).

- [ ] **Step 3: Sanity check imports**

```bash
.venv/bin/python -c "from api.schemas import StudyCreate, StudyCreated, StudyPatch, StudySummary, StudyDetail, SubmissionOut; print('OK')"
```

Expected: `OK`.

- [ ] **Step 4: Commit**

```bash
git add src/api/schemas.py
git commit -m "feat(api): add Pydantic schemas for Study endpoints"
```

---

## Task 7: `POST /api/studies` endpoint

**Files:**
- Create: `src/api/studies.py`
- Modify: `src/api/__init__.py`
- Modify: `src/app.py`
- Test: `tests/api/test_studies_api.py`

- [ ] **Step 1: Inspect the test client setup**

```bash
ls tests/api/ 2>/dev/null
cat tests/conftest.py 2>/dev/null | head -80
```

Note the `client` fixture / `isolated_database` fixture for use in the new test.

- [ ] **Step 2: Create the failing test**

Create `tests/api/__init__.py` (empty) if missing, then `tests/api/test_studies_api.py`:

```python
"""Tests for /api/studies endpoints."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_create_study_returns_201_with_initial_submission_id(client: TestClient) -> None:
    r = client.post(
        "/api/studies",
        json={"title": "Test Study", "pi_name": "Dr. Test", "description": "tiny"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["title"] == "Test Study"
    assert body["pi_name"] == "Dr. Test"
    assert body["description"] == "tiny"
    assert body["status"] == "draft"
    assert body["initial_submission_id"]
    assert body["id"]


def test_create_study_rejects_empty_title(client: TestClient) -> None:
    r = client.post("/api/studies", json={"title": "", "pi_name": "p"})
    assert r.status_code == 422


def test_create_study_writes_audit_event(client: TestClient) -> None:
    from sqlalchemy import select
    from db.models import AuditEvent
    from db.session import SessionLocal

    r = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    assert r.status_code == 201
    study_id = r.json()["id"]

    with SessionLocal() as s:
        events = s.execute(
            select(AuditEvent).where(AuditEvent.event_type == "study.created")
        ).scalars().all()
    matching = [e for e in events if (e.payload or {}).get("study_id") == study_id]
    assert len(matching) == 1
    assert matching[0].payload["initial_submission_id"]
```

- [ ] **Step 3: Run, verify fail**

```bash
.venv/bin/pytest tests/api/test_studies_api.py -v
```

Expected: 404 — `/api/studies` doesn't exist yet.

- [ ] **Step 4: Create the studies router**

Create `src/api/studies.py`:

```python
"""JSON API for studies — v0.3 top-level intake.

A Study owns one or more Submissions (initial / modification /
continuing_review / rni). Each Submission owns one or more Documents.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.schemas import StudyCreate, StudyCreated
from api.stages import initialize_stages
from db.models import AuditEvent, Study, Submission, SubmissionKind, StudyStatus
from db.session import get_session

router = APIRouter(prefix="/api/studies", tags=["studies"])


@router.post("", response_model=StudyCreated, status_code=201)
def create_study(
    body: StudyCreate, session: Session = Depends(get_session)
) -> StudyCreated:
    study = Study(
        title=body.title,
        pi_name=body.pi_name,
        description=body.description,
        status=StudyStatus.DRAFT,
    )
    session.add(study)
    session.flush()

    initial = Submission(study_id=study.id, kind=SubmissionKind.INITIAL)
    session.add(initial)
    session.flush()

    initialize_stages(session, initial.id)

    session.add(
        AuditEvent(
            event_type="study.created",
            payload={"study_id": study.id, "initial_submission_id": initial.id},
        )
    )
    session.commit()
    session.refresh(study)

    return StudyCreated(
        id=study.id,
        title=study.title,
        pi_name=study.pi_name,
        description=study.description,
        status=study.status,
        created_at=study.created_at,
        updated_at=study.updated_at,
        initial_submission_id=initial.id,
    )
```

- [ ] **Step 5: Wire the router into the app**

Open `src/api/__init__.py`. Add a line exporting `studies_router` alongside the existing routers (read the file first to match the existing pattern):

```bash
.venv/bin/python -c "print(open('src/api/__init__.py').read())"
```

Add an import:

```python
from api.studies import router as studies_router  # noqa: F401
```

In `src/app.py`, locate where `submissions_router` (or equivalent) is included with `app.include_router(...)`. Add an adjacent line:

```python
from api.studies import router as studies_router
app.include_router(studies_router)
```

- [ ] **Step 6: Run test, verify pass**

```bash
.venv/bin/pytest tests/api/test_studies_api.py -v
```

Expected: 3 tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/api/studies.py src/api/__init__.py src/app.py tests/api/test_studies_api.py tests/api/__init__.py
git commit -m "feat(api): POST /api/studies — create draft Study + initial Submission"
```

---

## Task 8: `GET /api/studies` (list)

**Files:**
- Modify: `src/api/studies.py`
- Test: `tests/api/test_studies_api.py`

- [ ] **Step 1: Append failing test**

In `tests/api/test_studies_api.py`:

```python
def test_list_studies_newest_first(client: TestClient) -> None:
    r1 = client.post("/api/studies", json={"title": "First", "pi_name": "p1"})
    r2 = client.post("/api/studies", json={"title": "Second", "pi_name": "p2"})
    assert r1.status_code == r2.status_code == 201

    r = client.get("/api/studies")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 2
    assert body[0]["title"] == "Second"
    assert body[1]["title"] == "First"
    assert body[0]["document_count"] == 0
    assert body[0]["status"] == "draft"
```

- [ ] **Step 2: Run, verify fail**

```bash
.venv/bin/pytest tests/api/test_studies_api.py::test_list_studies_newest_first -v
```

Expected: 405 Method Not Allowed (only POST is defined so far).

- [ ] **Step 3: Add list endpoint to `src/api/studies.py`**

Add imports at the top:

```python
from api.schemas import StudySummary
from api.stages import derive_current_stage, get_stages
```

Append to the bottom of `src/api/studies.py`:

```python
@router.get("", response_model=list[StudySummary])
def list_studies(
    session: Session = Depends(get_session),
) -> list[StudySummary]:
    studies = (
        session.query(Study).order_by(Study.created_at.desc()).all()
    )
    out: list[StudySummary] = []
    for s in studies:
        # current stage is derived from the latest open submission's stages
        latest_sub = max(s.submissions, key=lambda x: x.created_at, default=None)
        current_stage = None
        doc_count = 0
        if latest_sub is not None:
            stages = get_stages(session, latest_sub.id)
            current_stage = derive_current_stage(stages)
            doc_count = sum(len(sub.documents) for sub in s.submissions)
        out.append(
            StudySummary(
                id=s.id,
                title=s.title,
                pi_name=s.pi_name,
                status=s.status,
                document_count=doc_count,
                current_stage=current_stage,
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
        )
    return out
```

- [ ] **Step 4: Run, verify pass**

```bash
.venv/bin/pytest tests/api/test_studies_api.py -v
```

Expected: 4 tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/api/studies.py tests/api/test_studies_api.py
git commit -m "feat(api): GET /api/studies — list summary, newest first"
```

---

## Task 9: `GET /api/studies/:id` (detail)

**Files:**
- Modify: `src/api/studies.py`
- Test: `tests/api/test_studies_api.py`

- [ ] **Step 1: Append failing test**

```python
def test_get_study_detail_404_on_missing(client: TestClient) -> None:
    r = client.get("/api/studies/does-not-exist")
    assert r.status_code == 404


def test_get_study_detail_returns_submissions_and_documents(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "T", "pi_name": "P"})
    sid = cr.json()["id"]

    r = client.get(f"/api/studies/{sid}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == sid
    assert body["status"] == "draft"
    assert len(body["submissions"]) == 1
    sub = body["submissions"][0]
    assert sub["kind"] == "initial"
    assert sub["submitted_at"] is None
    assert sub["documents"] == []
    assert len(sub["stages"]) == 6  # one row per StageName
```

- [ ] **Step 2: Run, verify fail**

```bash
.venv/bin/pytest tests/api/test_studies_api.py::test_get_study_detail_404_on_missing -v
```

Expected: 405.

- [ ] **Step 3: Add detail endpoint**

Add to `src/api/studies.py`:

```python
from api.schemas import DocumentOut, StageOut, StudyDetail, SubmissionOut


@router.get("/{study_id}", response_model=StudyDetail)
def get_study(
    study_id: str, session: Session = Depends(get_session)
) -> StudyDetail:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")

    subs_out: list[SubmissionOut] = []
    for sub in sorted(study.submissions, key=lambda x: x.created_at):
        stages = get_stages(session, sub.id)
        subs_out.append(
            SubmissionOut(
                id=sub.id,
                kind=sub.kind,
                status=sub.status,
                submitted_at=sub.submitted_at,
                triage_classification=sub.triage_classification,
                corpus_version=sub.corpus_version,
                created_at=sub.created_at,
                documents=[DocumentOut.model_validate(d) for d in sub.documents],
                stages=[StageOut.model_validate(s) for s in stages],
            )
        )

    return StudyDetail(
        id=study.id,
        title=study.title,
        pi_name=study.pi_name,
        description=study.description,
        status=study.status,
        created_at=study.created_at,
        updated_at=study.updated_at,
        submissions=subs_out,
    )
```

- [ ] **Step 4: Run, verify pass**

```bash
.venv/bin/pytest tests/api/test_studies_api.py -v
```

Expected: 6 tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/api/studies.py tests/api/test_studies_api.py
git commit -m "feat(api): GET /api/studies/:id — full detail with submissions + stages"
```

---

## Task 10: `PATCH /api/studies/:id`

**Files:**
- Modify: `src/api/studies.py`
- Test: `tests/api/test_studies_api.py`

- [ ] **Step 1: Append failing test**

```python
def test_patch_study_updates_fields(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "Old", "pi_name": "PI"})
    sid = cr.json()["id"]

    r = client.patch(f"/api/studies/{sid}", json={"title": "New"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "New"
    assert r.json()["pi_name"] == "PI"  # unchanged


def test_patch_study_409_when_active(client: TestClient) -> None:
    from db.models import Study, StudyStatus
    from db.session import SessionLocal

    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    with SessionLocal() as s:
        study = s.get(Study, sid)
        study.status = StudyStatus.ACTIVE
        s.commit()

    r = client.patch(f"/api/studies/{sid}", json={"title": "x"})
    assert r.status_code == 409
```

- [ ] **Step 2: Run, verify fail**

```bash
.venv/bin/pytest tests/api/test_studies_api.py::test_patch_study_updates_fields -v
```

Expected: 405.

- [ ] **Step 3: Add PATCH endpoint**

In `src/api/studies.py`:

```python
from api.schemas import StudyPatch


@router.patch("/{study_id}", response_model=StudyDetail)
def patch_study(
    study_id: str,
    body: StudyPatch,
    session: Session = Depends(get_session),
) -> StudyDetail:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(
            status_code=409, detail="study is not draft; edits are blocked"
        )

    changed: list[str] = []
    if body.title is not None:
        study.title = body.title
        changed.append("title")
    if body.pi_name is not None:
        study.pi_name = body.pi_name
        changed.append("pi_name")
    if body.description is not None:
        study.description = body.description
        changed.append("description")

    if changed:
        session.add(
            AuditEvent(
                event_type="study.details_updated",
                payload={"study_id": study.id, "fields_changed": changed},
            )
        )
    session.commit()
    session.refresh(study)
    return get_study(study.id, session)
```

- [ ] **Step 4: Run, verify pass**

```bash
.venv/bin/pytest tests/api/test_studies_api.py -v
```

Expected: 8 tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/api/studies.py tests/api/test_studies_api.py
git commit -m "feat(api): PATCH /api/studies/:id — edit draft fields (409 once active)"
```

---

## Task 11: `POST /api/studies/:id/documents`

**Files:**
- Modify: `src/api/studies.py`
- Test: `tests/api/test_studies_api.py`

- [ ] **Step 1: Append failing test**

```python
def test_attach_document_201_and_audit(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]

    files = {"file": ("test.pdf", b"%PDF-1.4 minimal", "application/pdf")}
    r = client.post(
        f"/api/studies/{sid}/documents",
        files=files,
        data={"kind": "protocol"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "protocol"
    assert body["filename"] == "test.pdf"

    # Verify the document landed on the initial submission
    detail = client.get(f"/api/studies/{sid}").json()
    assert len(detail["submissions"][0]["documents"]) == 1


def test_attach_document_409_when_active(client: TestClient) -> None:
    from db.models import Study, StudyStatus
    from db.session import SessionLocal

    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    with SessionLocal() as s:
        s.get(Study, sid).status = StudyStatus.ACTIVE
        s.commit()

    files = {"file": ("t.pdf", b"%PDF", "application/pdf")}
    r = client.post(
        f"/api/studies/{sid}/documents", files=files, data={"kind": "protocol"}
    )
    assert r.status_code == 409


def test_attach_document_400_on_empty_upload(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    files = {"file": ("t.pdf", b"", "application/pdf")}
    r = client.post(
        f"/api/studies/{sid}/documents", files=files, data={"kind": "protocol"}
    )
    assert r.status_code == 400
```

- [ ] **Step 2: Run, verify fail**

```bash
.venv/bin/pytest tests/api/test_studies_api.py::test_attach_document_201_and_audit -v
```

Expected: 405.

- [ ] **Step 3: Add the endpoint**

Add to `src/api/studies.py`:

```python
from fastapi import BackgroundTasks, File, Form, UploadFile

from db.models import DocumentKind
from ingest.upload import attach_document
from pipeline import parse_and_deidentify


@router.post(
    "/{study_id}/documents", response_model=DocumentOut, status_code=201
)
async def attach_document_to_study(
    study_id: str,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    kind: str = Form(...),
    session: Session = Depends(get_session),
) -> DocumentOut:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(
            status_code=409, detail="study is not draft; documents are locked"
        )
    if file.filename is None:
        raise HTTPException(status_code=400, detail="filename required")
    try:
        kind_enum = DocumentKind(kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid kind: {kind}") from exc

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty upload")

    # Pick the open submission — initial while drafting.
    submission = next(
        (sub for sub in study.submissions if sub.submitted_at is None), None
    )
    if submission is None:
        raise HTTPException(
            status_code=409, detail="no open submission to attach document to"
        )

    document = attach_document(
        session, submission, kind=kind_enum, filename=file.filename, data=data
    )
    session.add(
        AuditEvent(
            event_type="study.document_attached",
            payload={
                "study_id": study.id,
                "submission_id": submission.id,
                "document_id": document.id,
                "kind": kind,
            },
        )
    )
    session.commit()
    session.refresh(document)

    background.add_task(parse_and_deidentify, document.id)
    return DocumentOut.model_validate(document)
```

- [ ] **Step 4: Run tests, verify pass**

```bash
.venv/bin/pytest tests/api/test_studies_api.py -v
```

Expected: 11 tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/api/studies.py tests/api/test_studies_api.py
git commit -m "feat(api): POST /api/studies/:id/documents — attach to open submission"
```

---

## Task 12: `POST /api/studies/:id/submit`

**Files:**
- Modify: `src/api/studies.py`
- Test: `tests/api/test_studies_api.py`

- [ ] **Step 1: Append failing tests**

```python
def test_submit_for_review_transitions_draft_to_active(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    files = {"file": ("p.pdf", b"%PDF", "application/pdf")}
    client.post(f"/api/studies/{sid}/documents", files=files, data={"kind": "protocol"})

    r = client.post(f"/api/studies/{sid}/submit")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "active"
    assert body["submissions"][0]["submitted_at"] is not None


def test_submit_for_review_409_when_already_active(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    files = {"file": ("p.pdf", b"%PDF", "application/pdf")}
    client.post(f"/api/studies/{sid}/documents", files=files, data={"kind": "protocol"})
    client.post(f"/api/studies/{sid}/submit")

    r = client.post(f"/api/studies/{sid}/submit")
    assert r.status_code == 409


def test_submit_for_review_422_with_zero_documents(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sid = cr.json()["id"]
    r = client.post(f"/api/studies/{sid}/submit")
    assert r.status_code == 422
```

- [ ] **Step 2: Run, verify fail**

```bash
.venv/bin/pytest tests/api/test_studies_api.py::test_submit_for_review_transitions_draft_to_active -v
```

Expected: 405.

- [ ] **Step 3: Add the endpoint**

Append to `src/api/studies.py`:

```python
from db.models import StageApplicability, StageName, SubmissionStage


@router.post("/{study_id}/submit", response_model=StudyDetail)
def submit_for_review(
    study_id: str, session: Session = Depends(get_session)
) -> StudyDetail:
    study = session.get(Study, study_id)
    if study is None:
        raise HTTPException(status_code=404, detail="study not found")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(status_code=409, detail="study already submitted")

    submission = next(
        (sub for sub in study.submissions if sub.submitted_at is None), None
    )
    if submission is None or len(submission.documents) == 0:
        raise HTTPException(
            status_code=422, detail="cannot submit: no documents attached"
        )

    now = datetime.utcnow()
    submission.submitted_at = now
    study.status = StudyStatus.ACTIVE

    intake = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission.id, stage_name=StageName.INTAKE)
        .one()
    )
    intake.applicability = StageApplicability.APPLICABLE
    intake.completed_at = now

    juris = (
        session.query(SubmissionStage)
        .filter_by(submission_id=submission.id, stage_name=StageName.JURISDICTIONAL)
        .one()
    )
    juris.applicability = StageApplicability.APPLICABLE
    juris.entered_at = now

    session.add(
        AuditEvent(
            event_type="study.submitted_for_review",
            payload={"study_id": study.id, "submission_id": submission.id},
        )
    )
    session.commit()
    return get_study(study.id, session)
```

- [ ] **Step 4: Run, verify pass**

```bash
.venv/bin/pytest tests/api/test_studies_api.py -v
```

Expected: 14 tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/api/studies.py tests/api/test_studies_api.py
git commit -m "feat(api): POST /api/studies/:id/submit — draft to active transition"
```

---

## Task 13: Trim `/api/submissions` to GET-only

**Files:**
- Modify: `src/api/submissions.py`
- Test: `tests/api/test_submission_compat.py`

- [ ] **Step 1: Create the compat test**

Create `tests/api/test_submission_compat.py`:

```python
"""GET /api/submissions/:id stays alive for Stage 2-6 panels (read-only)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_get_submission_detail_still_works(client: TestClient) -> None:
    cr = client.post("/api/studies", json={"title": "t", "pi_name": "p"})
    sub_id = cr.json()["initial_submission_id"]

    r = client.get(f"/api/submissions/{sub_id}")
    assert r.status_code == 200, r.text
    assert r.json()["id"] == sub_id


def test_post_submissions_is_gone(client: TestClient) -> None:
    r = client.post("/api/submissions")
    assert r.status_code in (404, 405)


def test_list_submissions_is_gone(client: TestClient) -> None:
    r = client.get("/api/submissions")
    assert r.status_code in (404, 405)
```

- [ ] **Step 2: Run, verify mixed pass/fail**

```bash
.venv/bin/pytest tests/api/test_submission_compat.py -v
```

Expected: `test_get_submission_detail_still_works` passes (existing endpoint); both removal tests fail (POST / GET list still exist).

- [ ] **Step 3: Trim `src/api/submissions.py`**

Open `src/api/submissions.py`. Remove the `create_submission_route` function (the `POST /api/submissions` handler) and the `list_submissions` function (the `GET /api/submissions` handler). Keep only:

```python
"""Read-only access to Submissions for Stage 2-6 panels."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.schemas import DocumentOut, StageOut, SubmissionDetail
from api.stages import derive_current_stage, get_stages
from db.models import Submission
from db.session import get_session

router = APIRouter(prefix="/api", tags=["submissions"])


@router.get("/submissions/{submission_id}", response_model=SubmissionDetail)
def get_submission(
    submission_id: str,
    session: Session = Depends(get_session),
) -> SubmissionDetail:
    submission = session.get(Submission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="submission not found")

    stages = get_stages(session, submission.id)
    return SubmissionDetail(
        id=submission.id,
        status=submission.status,
        current_stage=derive_current_stage(stages),
        created_at=submission.created_at,
        documents=[DocumentOut.model_validate(d) for d in submission.documents],
        stages=[StageOut.model_validate(s) for s in stages],
        corpus_version=submission.corpus_version,
    )
```

- [ ] **Step 4: Re-run all backend tests**

```bash
.venv/bin/pytest -q
```

Expected: all tests pass — the 26 originals (minus any that hit POST `/api/submissions`) plus the new ones.

If anything fails because an existing test used `POST /api/submissions`, update that test to use `POST /api/studies` + `POST /api/studies/:id/documents` instead.

- [ ] **Step 5: Commit**

```bash
git add src/api/submissions.py tests/api/test_submission_compat.py
git commit -m "refactor(api): trim /api/submissions to GET-only (read-path for stage panels)"
```

---

## Task 14: Backend integration smoke check

**Files:**
- (none — verification only)

- [ ] **Step 1: Run full pytest suite**

```bash
.venv/bin/pytest -v
```

Expected: every test passes. If any earlier test broke during refactor (e.g. fixture used `POST /api/submissions`), fix the fixture to use `POST /api/studies` first.

- [ ] **Step 2: Start the dev server and hit each endpoint manually**

```bash
.venv/bin/uvicorn app:app --port 8000 &
SERVER_PID=$!
sleep 2

# Create
curl -s -X POST http://localhost:8000/api/studies \
  -H "Content-Type: application/json" \
  -d '{"title":"Smoke","pi_name":"Dr X","description":"manual"}' | head -c 300

# List
echo; curl -s http://localhost:8000/api/studies | head -c 300

kill $SERVER_PID
```

Expected: JSON responses with the expected shape, no 500s.

- [ ] **Step 3: Commit checkpoint**

```bash
git commit --allow-empty -m "chore: backend study API integration verified"
```

---

## Task 15: Regenerate OpenAPI types for the frontend

**Files:**
- Modify: `frontend/src/api/types.gen.ts`

- [ ] **Step 1: Start the dev server**

```bash
.venv/bin/uvicorn app:app --port 8000 &
SERVER_PID=$!
sleep 2
```

- [ ] **Step 2: Run the codegen**

```bash
cd frontend && npm run gen:api && cd ..
```

Expected: `frontend/src/api/types.gen.ts` is regenerated and contains `StudyCreate`, `StudyCreated`, `StudyDetail`, etc.

- [ ] **Step 3: Verify the types compile**

```bash
cd frontend && npm run typecheck
cd ..
```

Expected: pre-existing errors only related to components that don't exist yet (e.g. `useStudies`). Note any.

- [ ] **Step 4: Stop the server and commit**

```bash
kill $SERVER_PID
git add frontend/src/api/types.gen.ts
git commit -m "chore(frontend): regenerate api types for Study endpoints"
```

---

## Task 16: `useStudies` hook

**Files:**
- Create: `frontend/src/hooks/useStudies.ts`

- [ ] **Step 1: Inspect the existing `useSubmissions` for patterns**

```bash
cat frontend/src/hooks/useSubmissions.ts 2>/dev/null
```

- [ ] **Step 2: Create the hook**

Create `frontend/src/hooks/useStudies.ts`:

```typescript
import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import type { components } from "@/api/types.gen";

type StudySummary = components["schemas"]["StudySummary"];
type StudyDetail = components["schemas"]["StudyDetail"];
type StudyCreate = components["schemas"]["StudyCreate"];
type StudyCreated = components["schemas"]["StudyCreated"];
type DocumentOut = components["schemas"]["DocumentOut"];

const API = "/api/studies";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export function useStudies() {
  return useQuery({
    queryKey: ["studies"],
    queryFn: async () => jsonOrThrow<StudySummary[]>(await fetch(API)),
    refetchInterval: 5000,
  });
}

export function useStudy(id: string | undefined) {
  return useQuery({
    queryKey: ["studies", id],
    enabled: Boolean(id),
    queryFn: async () => jsonOrThrow<StudyDetail>(await fetch(`${API}/${id}`)),
    refetchInterval: 3000,
  });
}

export function useCreateStudy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: StudyCreate) =>
      jsonOrThrow<StudyCreated>(
        await fetch(API, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["studies"] }),
  });
}

export function usePatchStudy(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (
      body: Partial<Pick<StudyCreate, "title" | "pi_name" | "description">>,
    ) =>
      jsonOrThrow<StudyDetail>(
        await fetch(`${API}/${id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["studies"] });
      qc.invalidateQueries({ queryKey: ["studies", id] });
    },
  });
}

export function useAttachDocument(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ file, kind }: { file: File; kind: string }) => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("kind", kind);
      return jsonOrThrow<DocumentOut>(
        await fetch(`${API}/${id}/documents`, { method: "POST", body: fd }),
      );
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["studies", id] }),
  });
}

export function useSubmitForReview(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<StudyDetail>(
        await fetch(`${API}/${id}/submit`, { method: "POST" }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["studies"] });
      qc.invalidateQueries({ queryKey: ["studies", id] });
    },
  });
}
```

- [ ] **Step 3: Typecheck**

```bash
cd frontend && npm run typecheck && cd ..
```

Expected: no new errors caused by this file. (Errors from `SubmissionPage.tsx` are OK — that file is being deleted later.)

- [ ] **Step 4: Commit**

```bash
git add frontend/src/hooks/useStudies.ts
git commit -m "feat(frontend): useStudies hook — Study CRUD + attach + submit"
```

---

## Task 17: `NewStudyPage`

**Files:**
- Create: `frontend/src/pages/NewStudyPage.tsx`

- [ ] **Step 1: Create the page**

Create `frontend/src/pages/NewStudyPage.tsx`:

```tsx
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useCreateStudy } from "@/hooks/useStudies";

export default function NewStudyPage() {
  const nav = useNavigate();
  const create = useCreateStudy();
  const [title, setTitle] = useState("");
  const [piName, setPiName] = useState("");
  const [description, setDescription] = useState("");

  const canSubmit = title.trim() && piName.trim() && !create.isPending;

  return (
    <div className="mx-auto max-w-2xl p-8">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">New Study</h1>
        <p className="text-sm text-muted-foreground">
          Create a draft study. You can attach documents on the next screen.
        </p>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>Study details</CardTitle>
          <CardDescription>
            Title and PI name are required. Description is optional.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            className="flex flex-col gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (!canSubmit) return;
              create.mutate(
                {
                  title: title.trim(),
                  pi_name: piName.trim(),
                  description: description.trim() || null,
                },
                {
                  onSuccess: (s) => {
                    toast.success(`Study ${s.id.slice(0, 8)} created.`);
                    nav(`/studies/${s.id}`);
                  },
                  onError: (err) =>
                    toast.error(
                      err instanceof Error ? err.message : "Create failed",
                    ),
                },
              );
            }}
          >
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">Title</span>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="h-9 rounded-md border border-border bg-background px-2 text-sm"
                maxLength={255}
                required
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">PI name</span>
              <input
                value={piName}
                onChange={(e) => setPiName(e.target.value)}
                className="h-9 rounded-md border border-border bg-background px-2 text-sm"
                maxLength={255}
                required
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">Description (optional)</span>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="min-h-[80px] rounded-md border border-border bg-background px-2 py-1.5 text-sm"
                maxLength={2000}
              />
            </label>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => nav("/")}
                disabled={create.isPending}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={!canSubmit}>
                {create.isPending ? "Creating…" : "Create study"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
```

- [ ] **Step 2: Typecheck**

```bash
cd frontend && npm run typecheck && cd ..
```

Expected: no errors from this file.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/pages/NewStudyPage.tsx
git commit -m "feat(frontend): NewStudyPage — title + PI + description form"
```

---

## Task 18: `DashboardPage` — studies list

**Files:**
- Modify: `frontend/src/pages/DashboardPage.tsx`

- [ ] **Step 1: Rewrite the page**

Replace the entire contents of `frontend/src/pages/DashboardPage.tsx`:

```tsx
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useStudies } from "@/hooks/useStudies";
import { cn } from "@/lib/utils";

const STATUS_TONE: Record<string, string> = {
  draft: "bg-muted text-muted-foreground",
  active: "bg-emerald-500/10 text-emerald-700",
  closed: "bg-slate-200 text-slate-700",
};

export default function DashboardPage() {
  const studies = useStudies();

  return (
    <div className="mx-auto max-w-5xl p-8">
      <header className="mb-8 flex items-baseline justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">IRB Explorer</h1>
          <p className="text-sm text-muted-foreground">
            6-stage advisory pipeline · v0.3
          </p>
        </div>
        <Button asChild>
          <Link to="/studies/new">New Study</Link>
        </Button>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>Studies</CardTitle>
          <CardDescription>
            {studies.data
              ? `${studies.data.length} total · refreshing every 5s`
              : "Loading…"}
          </CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          {studies.error ? (
            <div className="p-6 text-sm text-destructive">
              {String(studies.error)}
            </div>
          ) : !studies.data || studies.data.length === 0 ? (
            <div className="p-6 text-sm text-muted-foreground">
              No studies yet. Click <strong>New Study</strong> to begin.
            </div>
          ) : (
            <ul className="divide-y divide-border">
              {studies.data.map((s) => (
                <li key={s.id}>
                  <Link
                    to={`/studies/${s.id}`}
                    className={cn(
                      "flex items-center justify-between gap-4 p-4 hover:bg-accent",
                    )}
                  >
                    <div>
                      <div className="text-base font-medium">{s.title}</div>
                      <div className="mt-1 text-xs text-muted-foreground">
                        {s.pi_name} ·{" "}
                        <span className="font-mono">{s.id.slice(0, 8)}</span> ·{" "}
                        {s.document_count} document
                        {s.document_count === 1 ? "" : "s"} ·{" "}
                        {new Date(s.created_at).toLocaleString()}
                      </div>
                    </div>
                    <div className="flex gap-2 text-xs">
                      <span
                        className={cn(
                          "rounded-full px-2 py-1 font-medium",
                          STATUS_TONE[s.status] ?? STATUS_TONE.draft,
                        )}
                      >
                        {s.status}
                      </span>
                      <span className="rounded-full border border-border px-2 py-1">
                        stage: {s.current_stage ?? "—"}
                      </span>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
```

- [ ] **Step 2: Typecheck**

```bash
cd frontend && npm run typecheck && cd ..
```

Expected: no errors from this file.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/pages/DashboardPage.tsx
git commit -m "feat(frontend): rewrite Dashboard as Studies list with status pills"
```

---

## Task 19: `DocumentsPanel`

**Files:**
- Create: `frontend/src/components/DocumentsPanel.tsx`

- [ ] **Step 1: Create the panel**

Create `frontend/src/components/DocumentsPanel.tsx`:

```tsx
import { useRef, useState } from "react";
import { toast } from "sonner";

import type { components } from "@/api/types.gen";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useAttachDocument } from "@/hooks/useStudies";
import { cn } from "@/lib/utils";

type StudyDetail = components["schemas"]["StudyDetail"];
type DocumentOut = components["schemas"]["DocumentOut"];

interface KindGroup {
  label: string;
  kinds: { value: string; label: string }[];
}

const KIND_GROUPS: KindGroup[] = [
  {
    label: "Core",
    kinds: [
      { value: "complete_application", label: "Complete Application" },
      { value: "protocol", label: "Protocol" },
      { value: "consent", label: "Consent" },
      { value: "hipaa_auth", label: "HIPAA Authorization" },
    ],
  },
  {
    label: "Drug",
    kinds: [
      { value: "ib_drug_label", label: "IB / Drug Label" },
      { value: "pharmacy_manual", label: "Pharmacy Manual" },
      { value: "fda_ind_ide_letter", label: "IND/IDE FDA Letter" },
    ],
  },
  {
    label: "Device",
    kinds: [
      { value: "ifu_user_manual", label: "IFU / User Manual" },
      { value: "fda_510k_pma_order", label: "510(k) / PMA Order" },
    ],
  },
  {
    label: "Study-specific",
    kinds: [
      { value: "lab_manual", label: "Lab Manual" },
      { value: "survey", label: "Survey" },
      { value: "recruitment_material", label: "Recruitment Material" },
    ],
  },
  { label: "Other", kinds: [{ value: "other", label: "Other" }] },
];

const TERMINAL_PARSE = new Set(["done", "failed"]);
const TERMINAL_DEID = new Set(["done", "failed", "needs_human_review"]);

interface Props {
  study: StudyDetail;
}

export function DocumentsPanel({ study }: Props) {
  const isDraft = study.status === "draft";
  const submission = study.submissions[0]; // initial; later: open submission
  const docs = submission?.documents ?? [];

  const attach = useAttachDocument(study.id);
  const [kind, setKind] = useState("protocol");
  const fileRef = useRef<HTMLInputElement>(null);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Documents</CardTitle>
        <CardDescription>
          {isDraft
            ? "Attach documents to this draft study. Each file parses + de-identifies in the background."
            : "Read-only — the study is active. New documents require an amendment."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {isDraft && (
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              const file = fileRef.current?.files?.[0];
              if (!file) {
                toast.error("Choose a file first.");
                return;
              }
              attach.mutate(
                { file, kind },
                {
                  onSuccess: () => {
                    toast.success(`Attached ${file.name}`);
                    if (fileRef.current) fileRef.current.value = "";
                  },
                  onError: (err) =>
                    toast.error(
                      err instanceof Error ? err.message : "Upload failed",
                    ),
                },
              );
            }}
          >
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">File</span>
              <input
                ref={fileRef}
                type="file"
                accept=".pdf,.docx"
                className="text-sm"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">Kind</span>
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value)}
                className="h-9 rounded-md border border-border bg-background px-2 text-sm"
              >
                {KIND_GROUPS.map((g) => (
                  <optgroup key={g.label} label={g.label}>
                    {g.kinds.map((k) => (
                      <option key={k.value} value={k.value}>
                        {k.label}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </label>
            <Button type="submit" disabled={attach.isPending}>
              {attach.isPending ? "Uploading…" : "Attach document"}
            </Button>
          </form>
        )}

        {docs.length === 0 ? (
          <p className="text-sm text-muted-foreground">No documents.</p>
        ) : (
          docs.map((d: DocumentOut) => {
            const parseDone = TERMINAL_PARSE.has(d.parse_status);
            const deidDone = TERMINAL_DEID.has(d.deid_status);
            return (
              <div
                key={d.id}
                className="rounded-md border border-border p-4 text-sm"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-3">
                  <div>
                    <div className="font-medium">{d.filename}</div>
                    <div className="text-xs text-muted-foreground">
                      {d.kind} ·{" "}
                      {new Date(d.created_at).toLocaleTimeString()}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2 text-xs">
                    <Pill
                      label="parse"
                      value={d.parse_status}
                      done={parseDone}
                    />
                    <Pill label="de-id" value={d.deid_status} done={deidDone} />
                  </div>
                </div>
                {(d.parse_error || d.deid_error) && (
                  <div className="mt-3 rounded-md bg-destructive/10 p-2 text-xs text-destructive">
                    {d.parse_error && (
                      <div>
                        <span className="font-medium">parse:</span>{" "}
                        {d.parse_error}
                      </div>
                    )}
                    {d.deid_error && (
                      <div>
                        <span className="font-medium">de-id:</span>{" "}
                        {d.deid_error}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}
      </CardContent>
    </Card>
  );
}

function Pill({
  label,
  value,
  done,
}: {
  label: string;
  value: string;
  done: boolean;
}) {
  const failed = value === "failed" || value === "needs_human_review";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2 py-1 font-medium",
        failed && "bg-destructive/10 text-destructive",
        !failed && done && "bg-emerald-500/10 text-emerald-700",
        !failed && !done && "bg-muted text-muted-foreground",
      )}
    >
      <span className="font-normal text-muted-foreground">{label}</span>
      <span>{value.replace(/_/g, " ")}</span>
    </span>
  );
}
```

- [ ] **Step 2: Typecheck**

```bash
cd frontend && npm run typecheck && cd ..
```

Expected: no new errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/components/DocumentsPanel.tsx
git commit -m "feat(frontend): DocumentsPanel — kind dropdown + per-doc parse/deid pills"
```

---

## Task 20: `StudyPage`

**Files:**
- Create: `frontend/src/pages/StudyPage.tsx`

- [ ] **Step 1: Inspect existing SubmissionPage for what stage panels look like**

```bash
cat frontend/src/pages/SubmissionPage.tsx
```

Note any imports needed for the StageStepper.

- [ ] **Step 2: Create `StudyPage`**

Create `frontend/src/pages/StudyPage.tsx`:

```tsx
import { useParams, Link } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DocumentsPanel } from "@/components/DocumentsPanel";
import { StageStepper } from "@/components/StageStepper";
import { useStudy, useSubmitForReview } from "@/hooks/useStudies";
import { cn } from "@/lib/utils";

const STATUS_TONE: Record<string, string> = {
  draft: "bg-muted text-muted-foreground",
  active: "bg-emerald-500/10 text-emerald-700",
  closed: "bg-slate-200 text-slate-700",
};

const READY_PARSE = "done";
const READY_DEID = new Set(["done", "needs_human_review"]);

export default function StudyPage() {
  const { id } = useParams<{ id: string }>();
  const q = useStudy(id);
  const submit = useSubmitForReview(id ?? "");

  if (q.isLoading)
    return <div className="p-8 text-muted-foreground">Loading…</div>;
  if (q.error || !q.data)
    return (
      <div className="p-8">
        <p className="text-sm text-destructive">
          {q.error ? String(q.error) : "Study not found."}
        </p>
        <Link to="/" className="mt-2 inline-block text-sm underline">
          Back to dashboard
        </Link>
      </div>
    );

  const study = q.data;
  const isDraft = study.status === "draft";
  const submission = study.submissions[0];
  const readyDocs = (submission?.documents ?? []).filter(
    (d) => d.parse_status === READY_PARSE && READY_DEID.has(d.deid_status),
  );
  const canSubmit = readyDocs.length >= 1 && !submit.isPending;

  return (
    <div className="mx-auto max-w-5xl p-8 space-y-6">
      <header className="flex items-baseline justify-between">
        <div>
          <Link
            to="/"
            className="text-xs text-muted-foreground hover:underline"
          >
            ← Dashboard
          </Link>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">
            {study.title}
          </h1>
          <p className="text-sm text-muted-foreground">
            PI: {study.pi_name} ·{" "}
            <span className="font-mono">{study.id.slice(0, 8)}</span>
          </p>
          {study.description && (
            <p className="mt-2 max-w-xl text-sm text-muted-foreground">
              {study.description}
            </p>
          )}
        </div>
        <span
          className={cn(
            "rounded-full px-3 py-1 text-xs font-medium",
            STATUS_TONE[study.status] ?? STATUS_TONE.draft,
          )}
        >
          {study.status}
        </span>
      </header>

      {!isDraft && submission && <StageStepper stages={submission.stages} />}

      <DocumentsPanel study={study} />

      {isDraft && (
        <Card>
          <CardHeader>
            <CardTitle>Submit for review</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-4">
            <p className="text-sm text-muted-foreground">
              {readyDocs.length} document{readyDocs.length === 1 ? "" : "s"} ready
              (parsed + de-identified). At least one is required to submit.
            </p>
            <Button
              disabled={!canSubmit}
              onClick={() =>
                submit.mutate(undefined, {
                  onSuccess: () => toast.success("Submitted for review."),
                  onError: (err) =>
                    toast.error(
                      err instanceof Error ? err.message : "Submit failed",
                    ),
                })
              }
            >
              {submit.isPending ? "Submitting…" : "Submit for review"}
            </Button>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
```

- [ ] **Step 3: Typecheck**

```bash
cd frontend && npm run typecheck && cd ..
```

Expected: no new errors. If `StageStepper` props no longer match (the new shape passes `stages={...}`), update its prop type to accept `stages` as in the existing usage — read `frontend/src/components/StageStepper.tsx` to confirm.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/pages/StudyPage.tsx
git commit -m "feat(frontend): StudyPage workspace — documents + submit-for-review gating"
```

---

## Task 21: Update `App.tsx` routes

**Files:**
- Modify: `frontend/src/App.tsx`

- [ ] **Step 1: Inspect current routes**

```bash
cat frontend/src/App.tsx
```

- [ ] **Step 2: Update routes**

Edit `frontend/src/App.tsx`. Replace the route definitions so they match this shape (preserve any global providers / layouts):

```tsx
import { Routes, Route, Navigate } from "react-router-dom";

import DashboardPage from "@/pages/DashboardPage";
import NewStudyPage from "@/pages/NewStudyPage";
import StudyPage from "@/pages/StudyPage";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<DashboardPage />} />
      <Route path="/studies/new" element={<NewStudyPage />} />
      <Route path="/studies/:id" element={<StudyPage />} />
      <Route path="/submissions/:id" element={<Navigate to="/" replace />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
```

(If `App.tsx` wraps `<Routes>` in providers — QueryClientProvider, Toaster, etc. — preserve those wrappers and only replace the route definitions.)

- [ ] **Step 3: Typecheck**

```bash
cd frontend && npm run typecheck && cd ..
```

Expected: errors only from `SubmissionPage.tsx` (still imported by nothing now — about to be deleted).

- [ ] **Step 4: Commit**

```bash
git add frontend/src/App.tsx
git commit -m "feat(frontend): route / -> Dashboard, /studies/new, /studies/:id"
```

---

## Task 22: Delete obsolete frontend files

**Files:**
- Delete: `frontend/src/pages/SubmissionPage.tsx`
- Delete: `frontend/src/components/IntakePanel.tsx`
- Delete: `frontend/src/hooks/useSubmissions.ts`

- [ ] **Step 1: Confirm nothing imports them**

```bash
grep -rn "SubmissionPage\|IntakePanel\|useSubmissions" frontend/src/ --include="*.ts" --include="*.tsx"
```

Expected: no matches outside the files themselves. If there are matches, fix the callers first.

- [ ] **Step 2: Delete the files**

```bash
rm frontend/src/pages/SubmissionPage.tsx \
   frontend/src/components/IntakePanel.tsx \
   frontend/src/hooks/useSubmissions.ts
```

- [ ] **Step 3: Final typecheck**

```bash
cd frontend && npm run typecheck && cd ..
```

Expected: clean.

- [ ] **Step 4: Commit**

```bash
git add -A frontend/
git commit -m "chore(frontend): drop SubmissionPage, IntakePanel, useSubmissions"
```

---

## Task 23: End-to-end manual verification

**Files:**
- (none — verification only)

- [ ] **Step 1: Backend up, frontend up**

In one terminal:

```bash
.venv/bin/uvicorn app:app --port 8000 --reload
```

In another:

```bash
cd frontend && npm run dev
```

- [ ] **Step 2: Walk the golden path in the browser**

Open <http://localhost:5173/>. Verify each step:

  1. Dashboard shows "No studies yet."
  2. Click **New Study**. Fill title + PI name + description. Submit.
  3. Lands on `/studies/<id>`. Status pill says **draft**.
  4. Attach a small PDF as "Protocol." See parse status transition to `done` and de-id status transition to `done` / `needs_human_review`.
  5. Attach a second PDF as "Consent." Verify it lands in the documents list.
  6. **Submit for review** becomes enabled. Click it.
  7. Status flips to **active**. StageStepper appears with Stage 1 done, Stage 2 in progress.
  8. Back to dashboard. Study row shows updated status + document count.
  9. Refresh `/studies/<id>` — state persists (the "reopen" requirement).

- [ ] **Step 3: Stop servers, final test run**

```bash
.venv/bin/pytest -q
cd frontend && npm run typecheck && cd ..
```

Expected: all green.

- [ ] **Step 4: Final commit**

```bash
git commit --allow-empty -m "chore: v0.3 Study layer end-to-end verified"
```

- [ ] **Step 5: Summarize the branch**

```bash
git log --oneline main..HEAD
```

Note the commit list for the PR description.

---

## Self-review (already applied)

Spot-checks performed on this plan:

- **Spec coverage:** Tasks 1–14 cover spec §1 (model), §3 (API), §4 (migration + YAML), and §5 (audit events). Tasks 15–23 cover §2 (intake UI). §6 testing requirements are spread across Tasks 1, 2, 3, 4, 5, 7–13. §7 file map matches the "Files" listed in each task. §8 risks acknowledged in the design; no extra mitigation needed in code.
- **Placeholder scan:** no TBD/TODO; every code step has full code; every command has expected output.
- **Type consistency:** `StudyCreate` / `StudyCreated` / `StudyDetail` / `StudyPatch` / `StudySummary` / `SubmissionOut` shape declared in Task 6, used identically in Tasks 7–13 (backend) and Task 16 onward (frontend via openapi codegen). `StudyStatus` / `SubmissionKind` enum values referenced in code match enum declarations in Task 1.
- **Migration order:** Task 0 drops dev DB; Task 4 generates schema fresh; Tasks 5–13 assume schema exists.
