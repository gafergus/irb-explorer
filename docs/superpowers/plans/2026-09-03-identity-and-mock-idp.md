# Identity, Per-Module Roles and a Mock IdP — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the global `users.role` with per-module roles, add a time-limited vendor super-admin tier, and put every provider behind one login page — with a real in-process OIDC mock IdP, in its own database, as the demo default.

**Architecture:** Role stops being a property of a person and becomes a property of a person *in a module* (`user_module_roles`). Super-admin is not a role but an unexpired row in `super_admin_grants`, checked per request. Identity arrives through an `AuthProvider` seam that yields one `ExternalIdentity`; group→role mapping lives outside every provider, so a future SAML provider has exactly one job. Access is gated **at the router**, not the route, because every router already shares one prefix and one scope.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.0 (`Mapped`/`mapped_column`), Alembic, Pydantic v2, pytest; React 18 + TypeScript + TanStack Query + shadcn/ui.

**Spec:** `docs/superpowers/specs/2026-09-03-identity-and-module-roles-design.md`

## Global Constraints

- **Python 3.12.** Type hints everywhere. Functions under 100 lines.
- **Flat `src/` layout.** Modules import as their directory names; tests run with `PYTHONPATH=src`. Never create `src/irb_explorer/`.
- **Pydantic v2** for every API request/response model and settings model.
- **Audit gateway.** Every `audit_events` row goes through `src/audit/log.py::record_event`. Constructing `AuditEvent` anywhere else in `src/` fails `test_record_event_is_the_only_writer_in_src`.
- **Audit payload keys must be classified.** Any new payload key must be added to `REVIEWED_SAFE_KEYS` in `src/audit/redact.py` or a structural test fails.
- **New audit event types are namespaced by subsystem:** `auth.superadmin_granted`, `auth.superadmin_used`, `auth.superadmin_expired`, `auth.superadmin_revoked`.
- **Test isolation is automatic.** `tests/conftest.py`'s autouse `isolated_database` fixture gives each test its own temp SQLite file + `STORAGE_DIR` and applies all migrations. Never point a test at `./irb_explorer.db`.
- **Migration numbering:** this plan adds exactly one, `0028_identity_and_module_roles`, chained after `0027_clarification_letters`.
- **Run the suite as** `PYTHONPATH=src .venv/bin/pytest -q`. Frontend: `cd frontend && npm run typecheck && npx vitest run`.
- **Never hand-edit** `corpus/cfr_45_46/*.md`, `corpus/check_to_section.yaml`, `corpus/document_requirements.yaml`, or `src/letters/templates/*.md`.
- **`Module` enum values:** `irb_review`, `consent`. **`ModuleRole` values:** `admin`, `analyst` (super-admin is deliberately NOT a value here — see Task 2).
- **Super-admin scope is install-wide setup and diagnostics only.** It is never granted access to submissions, findings, determinations or letters.

---

## File Structure

**Created:**

| Path | Responsibility |
|---|---|
| `alembic/versions/0028_identity_and_module_roles.py` | Schema change + data migration off `users.role` |
| `src/auth/roles.py` | `Module`, `ModuleRole`, role lookup, super-admin grant checks |
| `src/auth/providers/__init__.py` | `AuthProvider` protocol, `ExternalIdentity`, provider selection |
| `src/auth/providers/oidc_provider.py` | The customer path, wrapping existing `src/auth/oidc.py` |
| `src/auth/providers/mock_provider.py` | Points the OIDC dance at the in-process mock IdP |
| `src/auth/providers/local_provider.py` | Offline single-user fallback, wrapping `src/auth/local.py` |
| `src/auth/mapping.py` | `groups → {Module: ModuleRole}`, provider-independent |
| `src/mockidp/db.py` | The mock IdP's own SQLite engine + `idp_users` table |
| `src/mockidp/server.py` | `/mock-idp/authorize`, `/token`, `/userinfo` |
| `src/api/admin/mockidp.py` | Admin CRUD for `idp_users` |
| `src/api/admin/vendor.py` | Grant / revoke super-admin |
| `tests/auth/test_module_roles.py`, `test_super_admin_grants.py`, `test_router_scoping.py`, `test_provider_seam.py`, `test_first_run.py` | |
| `tests/mockidp/test_oidc_roundtrip.py`, `test_idp_admin.py` | |
| `frontend/src/api/roles.ts`, `frontend/src/pages/admin/VendorAccessTab.tsx`, `frontend/src/components/ElevatedBanner.tsx` | |

**Modified:** `src/db/models.py`, `src/auth/dependency.py`, `src/api/admin/__init__.py`, `src/app.py`, `src/settings/models.py`, `src/audit/redact.py`, `frontend/src/pages/SignInPage.tsx`, `frontend/src/pages/AdminPage.tsx`, `frontend/src/pages/LandingPage.tsx`.

**Deleted:** `tests/branding/test_roles.py` is NOT deleted (it tests brand-admin gating). `tests/auth/test_reviewer_role.py` IS deleted and replaced in Task 6.

---

### Task 1: The `Module` and `ModuleRole` enums

**Files:**
- Create: `src/auth/roles.py`
- Test: `tests/auth/test_module_roles.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `Module` (StrEnum: `IRB_REVIEW = "irb_review"`, `CONSENT = "consent"`), `ModuleRole` (StrEnum: `ADMIN = "admin"`, `ANALYST = "analyst"`).

- [ ] **Step 1: Write the failing test**

```python
# tests/auth/test_module_roles.py
"""Roles are scoped to a module, and super-admin is not one of them."""

import pytest

from auth.roles import Module, ModuleRole


def test_the_two_modules_are_named():
    assert set(Module) == {Module.IRB_REVIEW, Module.CONSENT}
    assert Module.IRB_REVIEW == "irb_review"
    assert Module.CONSENT == "consent"


def test_module_role_has_exactly_two_values():
    """Super-admin is deliberately absent.

    It is install-wide and temporary, not module-scoped. Adding it here would
    make "permanent vendor access" representable in the schema, which is the
    one thing `super_admin_grants.expires_at` exists to prevent.
    """
    assert set(ModuleRole) == {ModuleRole.ADMIN, ModuleRole.ANALYST}


@pytest.mark.parametrize("forbidden", ["super_admin", "superadmin", "reviewer", "user"])
def test_dead_roles_are_not_module_roles(forbidden):
    assert forbidden not in set(ModuleRole)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_module_roles.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'auth.roles'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/auth/roles.py
"""Who a person is *in a module*, and who is temporarily a vendor.

Role used to be a property of a person (`users.role`). At an institution that
buys two products it is not: an analyst on IRB Review has no business in
Consent unless someone granted it.
"""

from __future__ import annotations

from enum import StrEnum


class Module(StrEnum):
    """An identifier, not an entitlement.

    Whether a module is installed and switched on is `module_entitlements`'
    question. This enum only says which module a role is scoped to — a role
    may be granted for a module that is not currently enabled, and simply does
    nothing until it is.
    """

    IRB_REVIEW = "irb_review"
    CONSENT = "consent"


class ModuleRole(StrEnum):
    """Two values, on purpose.

    Super-admin is absent because it is not module-scoped: it is install-wide
    and expires. Modelling it here would make permanent vendor access
    representable, and a schema that cannot express "forever" is a stronger
    guarantee than a convention that discourages it.
    """

    ADMIN = "admin"
    ANALYST = "analyst"


__all__ = ["Module", "ModuleRole"]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_module_roles.py -q`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add src/auth/roles.py tests/auth/test_module_roles.py
git commit -m "Make a role something you hold in a module, not in the system"
```

---

### Task 2: Migration 0028 — the tables

**Files:**
- Create: `alembic/versions/0028_identity_and_module_roles.py`
- Modify: `src/db/models.py` (add `UserModuleRole`, `SuperAdminGrant`; leave `User.role` in place for now — Task 3 removes its last reader)
- Test: `tests/auth/test_super_admin_grants.py`

**Interfaces:**
- Consumes: `Module`, `ModuleRole` from Task 1.
- Produces: ORM classes `UserModuleRole` (`user_id`, `module`, `role`, `granted_by`, `granted_at`) and `SuperAdminGrant` (`id`, `user_id`, `granted_by`, `reason`, `granted_at`, `expires_at`, `revoked_at`).

- [ ] **Step 1: Write the failing test**

```python
# tests/auth/test_super_admin_grants.py
"""An unexpired, unrevoked row IS the privilege.

There is no boolean to drift out of sync with it, and `expires_at` is NOT
NULL so that "forever" cannot be written down.
"""

from datetime import datetime, timedelta

import pytest
import sqlalchemy as sa

from db.models import SuperAdminGrant, User, UserModuleRole
from db.session import session_scope


def _user(s, email: str) -> User:
    row = User(subject_id=f"test:{email}", email=email, role="user")
    s.add(row)
    s.flush()
    return row


def test_expires_at_is_not_nullable():
    """Forever must be unrepresentable, not merely discouraged."""
    with pytest.raises(sa.exc.IntegrityError):
        with session_scope() as s:
            admin = _user(s, "admin@x")
            vendor = _user(s, "vendor@x")
            s.add(
                SuperAdminGrant(
                    user_id=vendor.id,
                    granted_by=admin.id,
                    reason="setup",
                    expires_at=None,
                )
            )


def test_reason_is_not_nullable():
    """The reason surfaces in the audit trail; an unexplained grant is the
    thing a security reviewer is looking for."""
    with pytest.raises(sa.exc.IntegrityError):
        with session_scope() as s:
            admin = _user(s, "admin2@x")
            vendor = _user(s, "vendor2@x")
            s.add(
                SuperAdminGrant(
                    user_id=vendor.id,
                    granted_by=admin.id,
                    reason=None,
                    expires_at=datetime.utcnow() + timedelta(hours=1),
                )
            )


def test_a_user_holds_at_most_one_role_per_module():
    with pytest.raises(sa.exc.IntegrityError):
        with session_scope() as s:
            u = _user(s, "dup@x")
            s.add(UserModuleRole(user_id=u.id, module="irb_review", role="analyst"))
            s.flush()
            s.add(UserModuleRole(user_id=u.id, module="irb_review", role="admin"))


def test_the_same_user_may_hold_different_roles_in_different_modules():
    with session_scope() as s:
        u = _user(s, "both@x")
        s.add(UserModuleRole(user_id=u.id, module="irb_review", role="admin"))
        s.add(UserModuleRole(user_id=u.id, module="consent", role="analyst"))
        s.flush()
        held = {
            r.module: r.role
            for r in s.query(UserModuleRole).filter_by(user_id=u.id).all()
        }
    assert held == {"irb_review": "admin", "consent": "analyst"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_super_admin_grants.py -q`
Expected: FAIL — `ImportError: cannot import name 'SuperAdminGrant' from 'db.models'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/db/models.py` (after the `User` class):

```python
class UserModuleRole(Base):
    """What a person may do *in one module*.

    Replaces `users.role`. The unique constraint is the interesting part: one
    role per person per module, so "is this analyst also an admin here?" has
    exactly one answer and no precedence rule to get wrong.
    """

    __tablename__ = "user_module_roles"
    __table_args__ = (UniqueConstraint("user_id", "module", name="uq_user_module"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True, nullable=False
    )
    module: Mapped[str] = mapped_column(String(32), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    granted_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True
    )
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SuperAdminGrant(Base):
    """Time-limited vendor elevation. The row IS the privilege.

    `expires_at` is NOT NULL because there is no permanent grant: a vendor with
    standing access to a system holding human-subjects data is the thing this
    design exists to prevent. Revocation sets `revoked_at` rather than deleting,
    so the audit trail keeps the fact that access once existed.
    """

    __tablename__ = "super_admin_grants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True, nullable=False
    )
    granted_by: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
```

Ensure `UniqueConstraint` and `Text` are in the existing `sqlalchemy` import line at the top of the file.

Then the migration:

```python
# alembic/versions/0028_identity_and_module_roles.py
"""Identity: per-module roles and time-limited vendor elevation.

`reviewer` disappears. SME ask 4.3 Q2 (2026-08-15) asked for a subject-matter
reviewer distinct from a system administrator and answered "Yes"; the product
owner reversed that on 2026-09-03 after the constraint was put to them. The
consequence is deliberate and recorded in the spec: an institution admin
regains control of what the model is taught. Existing reviewers map to
`irb_review:admin`, which is the role that keeps their access working.

Revision ID: 0028_identity_and_module_roles
Revises: 0027_clarification_letters
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0028_identity_and_module_roles"
down_revision = "0027_clarification_letters"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_module_roles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("module", sa.String(32), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("granted_by", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("granted_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("user_id", "module", name="uq_user_module"),
    )
    op.create_index(
        "ix_user_module_roles_user_id", "user_module_roles", ["user_id"]
    )
    op.create_table(
        "super_admin_grants",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column(
            "granted_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("granted_at", sa.DateTime, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.Column("revoked_at", sa.DateTime, nullable=True),
    )
    op.create_index(
        "ix_super_admin_grants_user_id", "super_admin_grants", ["user_id"]
    )

    # Carry every existing user across. `user` becomes an IRB Review analyst;
    # `reviewer` and `admin` both become IRB Review admins -- reviewer because
    # the role is being retired upward, not downward, and demoting a person
    # mid-upgrade would silently remove access they had yesterday.
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, role FROM users")).fetchall()
    now = sa.func.now()
    for user_id, role in rows:
        module_role = "analyst" if role == "user" else "admin"
        conn.execute(
            sa.text(
                "INSERT INTO user_module_roles "
                "(id, user_id, module, role, granted_at) "
                "VALUES (:id, :uid, 'irb_review', :role, CURRENT_TIMESTAMP)"
            ),
            {"id": f"{user_id}-irb", "uid": user_id, "role": module_role},
        )


def downgrade() -> None:
    op.drop_index("ix_super_admin_grants_user_id", "super_admin_grants")
    op.drop_table("super_admin_grants")
    op.drop_index("ix_user_module_roles_user_id", "user_module_roles")
    op.drop_table("user_module_roles")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_super_admin_grants.py -q`
Expected: PASS (4 tests)

Then confirm the chain is linear and the data migration runs:

Run: `PYTHONPATH=src .venv/bin/alembic heads`
Expected: exactly one head, `0028_identity_and_module_roles`

- [ ] **Step 5: Commit**

```bash
git add alembic/versions/0028_identity_and_module_roles.py src/db/models.py tests/auth/test_super_admin_grants.py
git commit -m "Give a grant an expiry it cannot be written without"
```

---

### Task 3: Role lookup and per-request super-admin

**Files:**
- Modify: `src/auth/roles.py`
- Test: `tests/auth/test_super_admin_grants.py` (append)

**Interfaces:**
- Consumes: `UserModuleRole`, `SuperAdminGrant` from Task 2.
- Produces:
  - `roles_for(user_id: str) -> dict[Module, ModuleRole]`
  - `is_super_admin(user_id: str, *, now: datetime | None = None) -> bool`
  - `active_grant(user_id: str, *, now: datetime | None = None) -> SuperAdminGrant | None`

- [ ] **Step 1: Write the failing test**

Append to `tests/auth/test_super_admin_grants.py`:

```python
from auth.roles import Module, ModuleRole, active_grant, is_super_admin, roles_for


def _grant(s, user_id, admin_id, *, hours: float, revoked: bool = False):
    row = SuperAdminGrant(
        user_id=user_id,
        granted_by=admin_id,
        reason="vendor setup",
        granted_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(hours=hours),
        revoked_at=datetime.utcnow() if revoked else None,
    )
    s.add(row)
    s.flush()
    return row


def test_roles_are_returned_per_module():
    with session_scope() as s:
        u = _user(s, "lookup@x")
        s.add(UserModuleRole(user_id=u.id, module="irb_review", role="admin"))
        s.add(UserModuleRole(user_id=u.id, module="consent", role="analyst"))
        uid = u.id
    assert roles_for(uid) == {
        Module.IRB_REVIEW: ModuleRole.ADMIN,
        Module.CONSENT: ModuleRole.ANALYST,
    }


def test_a_live_grant_makes_a_super_admin():
    with session_scope() as s:
        a, v = _user(s, "a1@x"), _user(s, "v1@x")
        _grant(s, v.id, a.id, hours=1)
        vid = v.id
    assert is_super_admin(vid) is True


def test_an_expired_grant_does_not():
    """Checked per request, so expiry takes effect without a re-login."""
    with session_scope() as s:
        a, v = _user(s, "a2@x"), _user(s, "v2@x")
        _grant(s, v.id, a.id, hours=-1)
        vid = v.id
    assert is_super_admin(vid) is False


def test_expiry_is_exclusive_at_the_boundary():
    with session_scope() as s:
        a, v = _user(s, "a3@x"), _user(s, "v3@x")
        row = _grant(s, v.id, a.id, hours=1)
        vid, exact = v.id, row.expires_at
    assert is_super_admin(vid, now=exact - timedelta(seconds=1)) is True
    assert is_super_admin(vid, now=exact) is False


def test_a_revoked_grant_does_not_survive_its_expiry_window():
    with session_scope() as s:
        a, v = _user(s, "a4@x"), _user(s, "v4@x")
        _grant(s, v.id, a.id, hours=8, revoked=True)
        vid = v.id
    assert is_super_admin(vid) is False
    assert active_grant(vid) is None


def test_a_user_with_no_grant_is_not_a_super_admin():
    with session_scope() as s:
        u = _user(s, "plain@x")
        uid = u.id
    assert is_super_admin(uid) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_super_admin_grants.py -q`
Expected: FAIL — `ImportError: cannot import name 'roles_for' from 'auth.roles'`

- [ ] **Step 3: Write minimal implementation**

Append to `src/auth/roles.py`:

```python
from datetime import datetime

from sqlalchemy import select

from db.models import SuperAdminGrant, UserModuleRole
from db.session import session_scope


def roles_for(user_id: str) -> dict[Module, ModuleRole]:
    """Every module role this person holds, keyed by module."""
    with session_scope() as s:
        rows = s.execute(
            select(UserModuleRole).where(UserModuleRole.user_id == user_id)
        ).scalars()
        return {Module(r.module): ModuleRole(r.role) for r in rows}


def active_grant(
    user_id: str, *, now: datetime | None = None
) -> SuperAdminGrant | None:
    """The live vendor grant for this person, or None.

    Deliberately queried per request rather than cached into the session:
    revocation must take effect on the next request, not at next login. A
    vendor whose access was pulled should lose it while they are still holding
    the page open.
    """
    moment = now or datetime.utcnow()
    with session_scope() as s:
        row = s.execute(
            select(SuperAdminGrant)
            .where(SuperAdminGrant.user_id == user_id)
            .where(SuperAdminGrant.revoked_at.is_(None))
            .where(SuperAdminGrant.expires_at > moment)
            .order_by(SuperAdminGrant.expires_at.desc())
        ).scalars().first()
        if row is not None:
            s.expunge(row)
        return row


def is_super_admin(user_id: str, *, now: datetime | None = None) -> bool:
    return active_grant(user_id, now=now) is not None
```

Extend `__all__` to `["Module", "ModuleRole", "roles_for", "active_grant", "is_super_admin"]`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_super_admin_grants.py -q`
Expected: PASS (10 tests)

- [ ] **Step 5: Commit**

```bash
git add src/auth/roles.py tests/auth/test_super_admin_grants.py
git commit -m "Check vendor elevation on the request, not on the session"
```

---

### Task 4: `AuthUser` carries module roles

**Files:**
- Modify: `src/auth/dependency.py:39-60` (`AuthUser`), `src/auth/dependency.py:63-72` (`to_auth_user`)
- Test: `tests/auth/test_module_roles.py` (append)

**Interfaces:**
- Consumes: `roles_for`, `is_super_admin` from Task 3.
- Produces: `AuthUser.module_roles: dict[Module, ModuleRole]`, `AuthUser.is_super_admin: bool`, methods `AuthUser.has_module(m) -> bool` and `AuthUser.is_module_admin(m) -> bool`, plus `AuthUser.is_install_admin` (admin of any module).

- [ ] **Step 1: Write the failing test**

Append to `tests/auth/test_module_roles.py`:

```python
from auth.dependency import AuthUser


def _auth_user(**kw) -> AuthUser:
    base = dict(
        id="u1",
        subject_id="mock:u1",
        email="a@x",
        module_roles={},
        is_super_admin=False,
    )
    return AuthUser(**{**base, **kw})


def test_an_analyst_on_one_module_is_not_on_another():
    """The whole point of per-module roles."""
    u = _auth_user(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    assert u.has_module(Module.IRB_REVIEW) is True
    assert u.has_module(Module.CONSENT) is False
    assert u.is_module_admin(Module.IRB_REVIEW) is False


def test_a_module_admin_is_an_install_admin():
    u = _auth_user(module_roles={Module.CONSENT: ModuleRole.ADMIN})
    assert u.is_module_admin(Module.CONSENT) is True
    assert u.is_install_admin is True


def test_an_analyst_is_not_an_install_admin():
    u = _auth_user(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    assert u.is_install_admin is False


def test_a_super_admin_is_not_automatically_a_module_admin():
    """Vendor access is setup and diagnostics, never subject data.

    Super-admin must not silently confer analyst reach over submissions,
    findings or letters -- that should be a louder, separate decision.
    """
    u = _auth_user(is_super_admin=True)
    assert u.is_super_admin is True
    assert u.has_module(Module.IRB_REVIEW) is False
    assert u.is_module_admin(Module.IRB_REVIEW) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_module_roles.py -q`
Expected: FAIL — `ValidationError` / unexpected keyword `module_roles`

- [ ] **Step 3: Write minimal implementation**

Replace `AuthUser`'s `role` field and both properties in `src/auth/dependency.py`:

```python
class AuthUser(BaseModel):
    """Request-scoped, route-handler-visible user. Decoupled from the
    SQLAlchemy model so handlers don't accidentally hold the session."""

    id: str
    subject_id: str
    email: str
    display_name: str | None = None
    institution: str | None = None
    module_roles: dict[Module, ModuleRole] = Field(default_factory=dict)
    is_super_admin: bool = False

    def has_module(self, module: Module) -> bool:
        """Any role at all in this module."""
        return module in self.module_roles

    def is_module_admin(self, module: Module) -> bool:
        return self.module_roles.get(module) is ModuleRole.ADMIN

    @property
    def is_install_admin(self) -> bool:
        """Admin of *something*, which is what install-wide surfaces need.

        Settings, audit export and retention are not owned by one module, and
        requiring admin of a specific module would lock out an institution
        that only bought the other one.
        """
        return ModuleRole.ADMIN in self.module_roles.values()
```

And `to_auth_user`:

```python
def to_auth_user(row: User) -> AuthUser:
    return AuthUser(
        id=row.id,
        subject_id=row.subject_id,
        email=row.email,
        display_name=row.display_name,
        institution=row.institution,
        module_roles=roles_for(row.id),
        is_super_admin=is_super_admin(row.id),
    )
```

Add `from pydantic import Field` and `from auth.roles import Module, ModuleRole, is_super_admin, roles_for` to the imports.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_module_roles.py -q`
Expected: PASS (8 tests)

- [ ] **Step 5: Commit**

```bash
git add src/auth/dependency.py tests/auth/test_module_roles.py
git commit -m "Let a request answer which modules its caller may enter"
```

---

### Task 5: Router-level gates replace `require_admin`

**Files:**
- Modify: `src/auth/dependency.py` (replace `require_admin` / `require_content_reviewer`)
- Modify: `src/api/admin/__init__.py`, and delete the now-redundant per-route `Depends(require_admin)` in `src/api/admin/{settings,users,retention,signal,mlpacks,environment,audit,documents}.py` and `src/web/brand_routes.py`
- Test: `tests/auth/test_router_scoping.py`

**Interfaces:**
- Consumes: `AuthUser` from Task 4.
- Produces: `require_module_admin(module: Module)` and `require_module_member(module: Module)` (both factories returning a FastAPI dependency), `require_install_admin()`, `require_super_admin()`.

**Scope per router — copied from the spec, §9. Verify each router's uniformity before deleting its per-route gates:**

| Router | Scope |
|---|---|
| `settings.py`, `brand_routes.py`, `mlpacks.py`, `environment.py`, `signal.py`, `audit.py`, `users.py`, `retention.py` | install |
| `documents.py`, `kb.py`, `learning.py` | **irb_review** |

- [ ] **Step 1: Write the failing test**

```python
# tests/auth/test_router_scoping.py
"""A router states its access rule once, and structurally.

43 per-route `Depends(require_admin)` decorations were not 43 decisions: the
sites cluster by file, every file is one APIRouter with one prefix, and every
route in a router shares a scope. Gating at the router makes the rule readable
without reading the routes -- and makes "someone forgot a decorator" a test
failure rather than a hole.
"""

import ast
import pathlib

import pytest

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def _sources():
    for path in list((SRC / "api").rglob("*.py")) + [SRC / "web" / "brand_routes.py"]:
        yield path, path.read_text()


def test_the_bare_require_admin_is_gone():
    """Its replacements say which module, or say install-wide on purpose."""
    offenders = [
        str(p.relative_to(SRC))
        for p, text in _sources()
        if "require_admin" in text
    ]
    assert offenders == [], (
        "require_admin no longer exists; use require_module_admin(Module.X) "
        f"or require_install_admin(). Still referenced in: {offenders}"
    )


def test_require_content_reviewer_is_gone():
    """The reviewer role was retired 2026-09-03 (spec decision 2)."""
    offenders = [
        str(p.relative_to(SRC))
        for p, text in _sources()
        if "require_content_reviewer" in text
    ]
    assert offenders == []


@pytest.mark.parametrize(
    "module_path",
    [
        "api/admin/settings.py",
        "api/admin/users.py",
        "api/admin/retention.py",
        "api/admin/signal.py",
        "api/admin/mlpacks.py",
        "api/admin/environment.py",
        "api/admin/audit.py",
        "api/admin/documents.py",
        "api/admin/kb.py",
        "api/admin/learning.py",
        "web/brand_routes.py",
    ],
)
def test_every_admin_router_declares_a_scope_at_the_router(module_path):
    """The APIRouter(...) call must carry `dependencies=[...]`.

    A mixed-scope router is allowed to keep route-level gates, but it must
    still declare a floor at the router -- otherwise a route added later
    inherits nothing.
    """
    text = (SRC / module_path).read_text()
    tree = ast.parse(text)
    router_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "APIRouter"
    ]
    assert router_calls, f"{module_path} defines no APIRouter"
    assert any(
        kw.arg == "dependencies" for call in router_calls for kw in call.keywords
    ), f"{module_path}: APIRouter must declare dependencies=[...]"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_router_scoping.py -q`
Expected: FAIL — `require_admin` still referenced in ten files

- [ ] **Step 3: Write minimal implementation**

Replace `require_admin` and `require_content_reviewer` in `src/auth/dependency.py`:

```python
def require_module_member(module: Module):
    """Any role in `module`. 404, not 403, when the caller has none.

    404 because a 403 tells a caller the feature exists. An institution that
    did not buy Consent should not learn about it from an error code.
    """

    def _dep(
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.has_module(module):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
        return current_user

    return _dep


def require_module_admin(module: Module):
    """Admin of `module`. 404 when the caller is not in the module at all,
    403 when they are in it but only as an analyst -- an analyst already knows
    the module exists, so hiding it from them buys nothing and confuses."""

    def _dep(
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.has_module(module):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
        if not current_user.is_module_admin(module):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Admin of {module.value} required",
            )
        return current_user

    return _dep


def require_install_admin():
    """Admin of any module, for surfaces no module owns.

    Settings, audit export, retention and components are install-wide.
    Requiring admin of a *specific* module here would lock out an institution
    that bought only the other one.
    """

    def _dep(
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.is_install_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin role required",
            )
        return current_user

    return _dep


def require_super_admin():
    """Live vendor elevation. Records that the privilege was *used*.

    The `_used` event is the one a security reviewer cares about: it says
    vendor access was not merely available but exercised, and on what.
    """

    def _dep(
        request: Request,
        current_user: Annotated[AuthUser, Depends(get_current_user)],
    ) -> AuthUser:
        if not current_user.is_super_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Vendor access required",
            )
        record_event(
            event_type="auth.superadmin_used",
            user_id=current_user.id,
            payload={"path": request.url.path, "method": request.method},
        )
        return current_user

    return _dep
```

Add imports: `from fastapi import Request`, `from audit.log import record_event`, `from auth.roles import Module`.

Then in `src/api/admin/__init__.py`, replace the single admin router + reviewer sibling with three scoped routers:

```python
#: Install-wide: settings, users, retention, signal, components, environment,
#: audit. No module owns these.
router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_install_admin())],
)
router.include_router(settings_router)
router.include_router(users_router)
router.include_router(retention_router)
router.include_router(signal_router)
router.include_router(mlpacks_router)
router.include_router(environment_router)
router.include_router(audit_router)

#: IRB Review's own admin surfaces. Same `/api/admin` prefix -- the URL an
#: operator types does not change, only who may reach it. A sibling router
#: rather than a child, because a FastAPI child cannot loosen a dependency its
#: parent declares.
irb_router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_module_admin(Module.IRB_REVIEW))],
)
irb_router.include_router(kb_router)
irb_router.include_router(kb_context_router)
irb_router.include_router(learning_router)
irb_router.include_router(documents_router)
```

Update the module docstring to record the reversal rather than the retired two-gate rationale. In `src/app.py`, replace `app.include_router(admin_reviewer_router)` with `app.include_router(admin_irb_router)` and update the import.

Then delete every per-route `dependencies=[Depends(require_admin)]` / `Depends(require_content_reviewer)` in the ten listed files, and give `src/web/brand_routes.py`'s `APIRouter(...)` `dependencies=[Depends(require_install_admin())]`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_router_scoping.py -q`
Expected: PASS (13 tests)

Then the whole suite, since this touches every admin route:

Run: `PYTHONPATH=src .venv/bin/pytest -q`
Expected: failures only in `tests/auth/test_reviewer_role.py` (deleted in Task 6) and any test constructing `AuthUser(role=...)` — update those to `module_roles={...}`.

- [ ] **Step 5: Commit**

```bash
git add src/auth/dependency.py src/api/admin/ src/web/brand_routes.py src/app.py tests/auth/test_router_scoping.py
git commit -m "State a router's access rule once, where its routes cannot miss it"
```

---

### Task 6: Retire the reviewer role, with a successor test

**Files:**
- Delete: `tests/auth/test_reviewer_role.py`
- Create: `tests/auth/test_reviewer_role_retired.py`
- Modify: `src/db/models.py` (drop `UserRole.REVIEWER` and `CONTENT_REVIEWER_ROLES`)

**Interfaces:**
- Consumes: Task 5's router scoping.
- Produces: nothing new; removes `UserRole.REVIEWER`, `CONTENT_REVIEWER_ROLES`, `AuthUser.is_content_reviewer`.

- [ ] **Step 1: Write the failing test**

```python
# tests/auth/test_reviewer_role_retired.py
"""`reviewer` was retired on purpose, and this is where that is recorded.

SME ask 4.3 Q2 (2026-08-15) asked whether the software should grow a
subject-matter reviewer distinct from a system administrator, and answered
"Yes" -- the reasoning being that at an IRB the person who administers the
software is not the person who decides what it is taught. The product owner
reversed that on 2026-09-03 after the constraint was put to them.

`tests/auth/test_reviewer_role.py` is deleted, and this replaces it. A deleted
test with no successor is how a decision quietly becomes an accident: six
months on, nothing would distinguish "we removed this deliberately" from "we
broke this and no test noticed".

**The consequence is live:** an institution admin now controls what the model
is taught. If the SMEs are still the owners of that question, it goes back to
them -- but it goes back as a decision to revisit, not as a bug.
"""

import pathlib

import pytest

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def test_the_reviewer_role_no_longer_exists():
    from db.models import UserRole

    assert "reviewer" not in set(UserRole)


def test_nothing_in_src_still_gates_on_a_content_reviewer():
    offenders = [
        str(p.relative_to(SRC))
        for p in SRC.rglob("*.py")
        if "is_content_reviewer" in p.read_text()
        or "CONTENT_REVIEWER_ROLES" in p.read_text()
    ]
    assert offenders == []


@pytest.mark.parametrize("path", ["/api/admin/kb/settings", "/api/admin/learning/policy"])
def test_the_surfaces_reviewer_used_to_hold_are_now_irb_admin(client_factory, path):
    """The knowledge base and calibration moved *up* to irb_review:admin.

    They did not become open. An analyst reaching them would be the actual
    regression this reversal could have caused.
    """
    from auth.roles import Module, ModuleRole

    analyst = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    assert analyst.get(path).status_code == 403

    admin = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN})
    assert admin.get(path).status_code == 200
```

Add to `tests/conftest.py`:

```python
@pytest.fixture
def client_factory():
    """A TestClient whose caller holds exactly the roles you name.

    Overrides `get_current_user` rather than performing a login, so a role
    test is about the gate and not about the provider.
    """
    from fastapi.testclient import TestClient

    from app import create_app
    from auth.dependency import AuthUser, get_current_user

    def _make(*, module_roles=None, is_super_admin=False, user_id="test-user"):
        app = create_app()
        user = AuthUser(
            id=user_id,
            subject_id=f"test:{user_id}",
            email=f"{user_id}@example.test",
            module_roles=module_roles or {},
            is_super_admin=is_super_admin,
        )
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app)

    return _make
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_reviewer_role_retired.py -q`
Expected: FAIL — `assert 'reviewer' not in set(UserRole)`

- [ ] **Step 3: Write minimal implementation**

```bash
git rm tests/auth/test_reviewer_role.py
```

In `src/db/models.py`, remove `REVIEWER = "reviewer"` from `UserRole` and delete the `CONTENT_REVIEWER_ROLES` frozenset. Replace the `UserRole` docstring's ask-4.3 rationale with a pointer to the reversal:

```python
class UserRole(StrEnum):
    """Legacy column, retained only so migration 0028 can read it.

    Live authorization is `user_module_roles` (see `auth/roles.py`). `reviewer`
    was retired 2026-09-03 -- the reversal and its consequence are recorded in
    `tests/auth/test_reviewer_role_retired.py`.
    """

    USER = "user"
    ADMIN = "admin"
```

Delete `AuthUser.is_content_reviewer` from `src/auth/dependency.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/ -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A tests/auth/ src/db/models.py src/auth/dependency.py tests/conftest.py
git commit -m "Retire the reviewer role, and leave a test saying we meant to"
```

---

### Task 7: The provider seam

**Files:**
- Create: `src/auth/providers/__init__.py`, `src/auth/providers/oidc_provider.py`, `src/auth/providers/local_provider.py`, `src/auth/mapping.py`
- Modify: `src/settings/models.py` (`AuthSettings.provider`)
- Test: `tests/auth/test_provider_seam.py`

**Interfaces:**
- Consumes: `Module`, `ModuleRole` from Task 1.
- Produces:
  - `ExternalIdentity` (Pydantic: `subject_id: str`, `email: str`, `display_name: str | None`, `groups: list[str]`)
  - `AuthProvider` protocol: `name: str`, `begin_login(request) -> Response`, `complete_login(request) -> ExternalIdentity`
  - `active_provider() -> AuthProvider`
  - `map_groups(groups: list[str]) -> dict[Module, ModuleRole]`

- [ ] **Step 1: Write the failing test**

```python
# tests/auth/test_provider_seam.py
"""`ExternalIdentity` is the entire contract between a provider and the app.

Nothing provider-specific may escape past it -- that is what makes the SAML
slot cheap later: a SAML provider will have exactly one job, producing one of
these, with no changes to sessions, roles or gates.
"""

import pytest

from auth.mapping import map_groups
from auth.providers import ExternalIdentity, active_provider
from auth.roles import Module, ModuleRole


def test_external_identity_carries_no_provider_details():
    assert set(ExternalIdentity.model_fields) == {
        "subject_id",
        "email",
        "display_name",
        "groups",
    }


def test_groups_map_to_module_roles(settings_store):
    settings_store.put_auth_group_map(
        {"irb-analysts": "irb_review:analyst", "irb-admins": "irb_review:admin"}
    )
    assert map_groups(["irb-analysts"]) == {Module.IRB_REVIEW: ModuleRole.ANALYST}


def test_an_unmapped_group_grants_nothing(settings_store):
    """A directory has groups we know nothing about. Silence, not a crash,
    and certainly not a default role."""
    settings_store.put_auth_group_map({"irb-analysts": "irb_review:analyst"})
    assert map_groups(["finance-team", "all-staff"]) == {}


def test_admin_wins_when_a_user_is_in_both_groups(settings_store):
    """Someone in irb-analysts and irb-admins is an admin.

    The alternative -- last-wins on dict order -- makes a person's access
    depend on the order their IdP happened to list their groups.
    """
    settings_store.put_auth_group_map(
        {"irb-analysts": "irb_review:analyst", "irb-admins": "irb_review:admin"}
    )
    assert map_groups(["irb-analysts", "irb-admins"]) == {
        Module.IRB_REVIEW: ModuleRole.ADMIN
    }
    assert map_groups(["irb-admins", "irb-analysts"]) == {
        Module.IRB_REVIEW: ModuleRole.ADMIN
    }


@pytest.mark.parametrize("provider", ["mock", "oidc", "local"])
def test_every_configured_provider_resolves(settings_store, provider):
    settings_store.put_auth_provider(provider)
    assert active_provider().name == provider


def test_an_unknown_provider_is_refused(settings_store):
    settings_store.put_auth_provider("saml")
    with pytest.raises(ValueError, match="saml"):
        active_provider()
```

Add a `settings_store` fixture to `tests/conftest.py` that writes `AuthSettings` through `src/settings/store.py` (never the table directly).

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_provider_seam.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'auth.providers'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/auth/providers/__init__.py
"""One protocol, three implementations, a fourth slot reserved.

SAML is deliberately not written. Building it blind produces code that looks
finished and fails on first contact -- attribute names, NameID format, signing
and encryption choices and metadata exchange are all per-IdP. What makes SAML
cheap later is this seam, not a speculative implementation written against no
counterparty.
"""

from __future__ import annotations

from typing import Protocol

from fastapi import Request, Response
from pydantic import BaseModel, Field


class ExternalIdentity(BaseModel):
    """Everything the app learns from a provider, and nothing more."""

    subject_id: str
    email: str
    display_name: str | None = None
    groups: list[str] = Field(default_factory=list)


class AuthProvider(Protocol):
    name: str

    def begin_login(self, request: Request) -> Response: ...

    def complete_login(self, request: Request) -> ExternalIdentity: ...


def active_provider() -> AuthProvider:
    """The provider named in settings.

    The login page names it, so a demo cannot silently exercise a different
    code path from the one that ships.
    """
    from settings.store import get_auth_settings

    name = get_auth_settings().provider
    if name == "mock":
        from auth.providers.mock_provider import MockProvider

        return MockProvider()
    if name == "oidc":
        from auth.providers.oidc_provider import OIDCProvider

        return OIDCProvider()
    if name == "local":
        from auth.providers.local_provider import LocalProvider

        return LocalProvider()
    raise ValueError(f"unknown auth provider: {name!r}")
```

```python
# src/auth/mapping.py
"""groups -> {Module: ModuleRole}, outside every provider.

Written once and reused by all of them. This is the half of federated login
that is genuinely ours: a provider's job ends at producing an
`ExternalIdentity`, and what an institution's group names mean is an
institution's decision, edited by an admin.
"""

from __future__ import annotations

from auth.roles import Module, ModuleRole

#: Admin beats analyst. Without an explicit precedence, a person in both
#: groups gets whichever their IdP happened to list last.
_PRECEDENCE = {ModuleRole.ANALYST: 0, ModuleRole.ADMIN: 1}


def map_groups(groups: list[str]) -> dict[Module, ModuleRole]:
    from settings.store import get_auth_settings

    table = get_auth_settings().group_map
    out: dict[Module, ModuleRole] = {}
    for group in groups:
        target = table.get(group)
        if not target or ":" not in target:
            continue
        raw_module, raw_role = target.split(":", 1)
        try:
            module, role = Module(raw_module), ModuleRole(raw_role)
        except ValueError:
            continue
        held = out.get(module)
        if held is None or _PRECEDENCE[role] > _PRECEDENCE[held]:
            out[module] = role
    return out
```

Add to `AuthSettings` in `src/settings/models.py`:

```python
    provider: Literal["mock", "oidc", "local"] = "mock"
    group_map: dict[str, str] = Field(default_factory=dict)
```

`oidc_provider.py` and `local_provider.py` wrap the existing `src/auth/oidc.py` and `src/auth/local.py`, converting their claims into `ExternalIdentity` (`groups` from the `groups` claim, defaulting to `[]`).

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_provider_seam.py -q`
Expected: PASS (9 tests)

- [ ] **Step 5: Commit**

```bash
git add src/auth/providers/ src/auth/mapping.py src/settings/models.py tests/auth/test_provider_seam.py tests/conftest.py
git commit -m "Let a provider's only job be producing one identity"
```

---

### Task 8: The mock IdP, in its own database

**Files:**
- Create: `src/mockidp/db.py`, `src/mockidp/server.py`, `src/auth/providers/mock_provider.py`
- Modify: `src/app.py` (mount the mock IdP router when `provider == "mock"`)
- Test: `tests/mockidp/test_oidc_roundtrip.py`

**Interfaces:**
- Consumes: `ExternalIdentity` from Task 7.
- Produces: `idp_session()` (a session against `<data dir>/mock-idp.db`), `IdpUser` (`subject_id`, `email`, `display_name`, `password_hash`, `groups`), `mockidp_router` serving `/mock-idp/authorize`, `/mock-idp/token`, `/mock-idp/userinfo`.

- [ ] **Step 1: Write the failing test**

```python
# tests/mockidp/test_oidc_roundtrip.py
"""A real redirect/code/token/claims round trip, in process.

A mock that skips the dance rehearses nothing -- the failure modes worth
finding before a customer's IdP are exactly the ones a shortcut removes. In
process means no network, so it still works on a client's guest wifi.
"""

from urllib.parse import parse_qs, urlparse

import pytest

from mockidp.db import create_idp_user, idp_db_path


def test_the_idp_has_its_own_database(tmp_path, monkeypatch):
    """Separate from the app DB on purpose.

    You can add a user to "the directory" without touching app data, and the
    app learns about them only through claims -- which is how the real
    integration will behave.
    """
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert idp_db_path().name == "mock-idp.db"
    assert idp_db_path().parent == tmp_path


def test_a_full_round_trip_yields_claims(mock_idp_client):
    create_idp_user(
        subject_id="s-1",
        email="analyst@uni.test",
        display_name="A Analyst",
        password="pw",
        groups=["irb-analysts"],
    )

    start = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    assert start.status_code == 307
    authorize = urlparse(start.headers["location"])
    assert authorize.path == "/mock-idp/authorize"
    state = parse_qs(authorize.query)["state"][0]

    posted = mock_idp_client.post(
        "/mock-idp/authorize",
        data={"username": "analyst@uni.test", "password": "pw", "state": state},
        follow_redirects=False,
    )
    callback = urlparse(posted.headers["location"])
    code = parse_qs(callback.query)["code"][0]

    done = mock_idp_client.get(
        f"/api/auth/callback?code={code}&state={state}", follow_redirects=False
    )
    assert done.status_code in (302, 307)

    me = mock_idp_client.get("/api/auth/me").json()
    assert me["email"] == "analyst@uni.test"
    assert me["module_roles"] == {"irb_review": "analyst"}


def test_a_bad_password_yields_no_code(mock_idp_client):
    create_idp_user(
        subject_id="s-2", email="x@uni.test", password="right", groups=[]
    )
    start = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    resp = mock_idp_client.post(
        "/mock-idp/authorize",
        data={"username": "x@uni.test", "password": "wrong", "state": state},
        follow_redirects=False,
    )
    assert resp.status_code == 401


def test_a_code_cannot_be_replayed(mock_idp_client):
    """One-time codes are part of the dance worth rehearsing."""
    create_idp_user(
        subject_id="s-3", email="r@uni.test", password="pw", groups=["irb-admins"]
    )
    start = mock_idp_client.get("/api/auth/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    posted = mock_idp_client.post(
        "/mock-idp/authorize",
        data={"username": "r@uni.test", "password": "pw", "state": state},
        follow_redirects=False,
    )
    code = parse_qs(urlparse(posted.headers["location"]).query)["code"][0]
    assert mock_idp_client.get(
        f"/api/auth/callback?code={code}&state={state}", follow_redirects=False
    ).status_code in (302, 307)
    second = mock_idp_client.get(
        f"/api/auth/callback?code={code}&state={state}", follow_redirects=False
    )
    assert second.status_code == 401


def test_a_mismatched_state_is_refused(mock_idp_client):
    create_idp_user(subject_id="s-4", email="s@uni.test", password="pw", groups=[])
    resp = mock_idp_client.get(
        "/api/auth/callback?code=whatever&state=not-the-one",
        follow_redirects=False,
    )
    assert resp.status_code == 401
```

Add a `mock_idp_client` fixture to `tests/conftest.py`: sets `AuthSettings.provider = "mock"`, sets the group map to `{"irb-analysts": "irb_review:analyst", "irb-admins": "irb_review:admin"}`, points `DATA_DIR` at `tmp_path`, and returns a `TestClient(create_app())`.

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/mockidp/ -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'mockidp'`

- [ ] **Step 3: Write minimal implementation**

`src/mockidp/db.py` — its own engine at `<data dir>/mock-idp.db`, its own `declarative_base()` (never `db.models.Base`, which would put `idp_users` in the app database), a single `idp_users` table created on first use, `groups` stored as a JSON list, `password_hash` via the same hasher `src/auth/local.py` already uses.

`src/mockidp/server.py` — `GET /mock-idp/authorize` renders a username/password form; `POST` verifies and redirects to the callback with a one-time code held in an in-process dict keyed by `(code, state)`; `POST /mock-idp/token` exchanges the code once and deletes it; `GET /mock-idp/userinfo` returns `sub`, `email`, `name`, `groups`.

`src/auth/providers/mock_provider.py` — `name = "mock"`; `begin_login` generates `state`, stores it in the session cookie, redirects to `/mock-idp/authorize`; `complete_login` verifies `state`, exchanges the code, and returns an `ExternalIdentity`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/mockidp/ -q`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add src/mockidp/ src/auth/providers/mock_provider.py src/app.py tests/mockidp/ tests/conftest.py
git commit -m "Rehearse the real login dance, over a directory of our own"
```

---

### Task 9: One login page, and first run per provider

**Files:**
- Modify: `src/api/auth.py` (add `/api/auth/login`, `/api/auth/callback`, `/api/auth/provider`), `src/auth/bootstrap.py`
- Test: `tests/auth/test_first_run.py`

**Interfaces:**
- Consumes: `active_provider()` (Task 7), `map_groups` (Task 7), mock IdP (Task 8).
- Produces: `GET /api/auth/provider -> {"provider": str, "setup_required": bool}`.

- [ ] **Step 1: Write the failing test**

```python
# tests/auth/test_first_run.py
"""First run differs by provider, and then disappears for good."""

import pytest


def test_setup_creates_the_first_admin_in_both_places(mock_idp_client):
    """Under `mock`, the first admin exists twice: an idp_users row in the
    directory and a users row in the app. Even the first admin then signs in
    through the OIDC dance, so the demo rehearses the real flow from the very
    first login."""
    from mockidp.db import find_idp_user

    resp = mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "boss@uni.test", "password": "pw", "display_name": "Boss"},
    )
    assert resp.status_code == 201
    assert find_idp_user("boss@uni.test") is not None

    me = mock_idp_client.get("/api/auth/provider").json()
    assert me["setup_required"] is False


def test_setup_404s_once_an_admin_exists(mock_idp_client):
    """Permanently. A live setup endpoint on a deployed system is a way in."""
    mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "boss2@uni.test", "password": "pw", "display_name": "B"},
    )
    second = mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "sneak@uni.test", "password": "pw", "display_name": "S"},
    )
    assert second.status_code == 404


def test_the_first_admin_is_admin_of_every_installed_module(mock_idp_client):
    from auth.roles import Module, ModuleRole, roles_for
    from db.models import User
    from db.session import session_scope

    mock_idp_client.post(
        "/api/auth/setup",
        json={"email": "boss3@uni.test", "password": "pw", "display_name": "B"},
    )
    with session_scope() as s:
        uid = s.query(User).filter_by(email="boss3@uni.test").one().id
    assert roles_for(uid)[Module.IRB_REVIEW] is ModuleRole.ADMIN


def test_under_oidc_setup_creates_nobody(oidc_client):
    """Reuses BOOTSTRAP_ADMIN_EMAIL: the first federated identity matching
    that address is granted admin. Creating a local account under `oidc` would
    be a second way in that the institution's IdP does not know about."""
    assert oidc_client.post(
        "/api/auth/setup",
        json={"email": "x@uni.test", "password": "pw", "display_name": "X"},
    ).status_code == 404


def test_the_login_page_names_the_active_provider(mock_idp_client):
    """So a demo cannot silently exercise a different path from what ships."""
    assert mock_idp_client.get("/api/auth/provider").json()["provider"] == "mock"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_first_run.py -q`
Expected: FAIL — 404 on `/api/auth/provider`

- [ ] **Step 3: Write minimal implementation**

In `src/api/auth.py` add `GET /api/auth/provider` (name + whether any user exists), `GET /api/auth/login` (delegates to `active_provider().begin_login`), `GET /api/auth/callback` (delegates to `complete_login`, then upserts the `User`, applies `map_groups` to `user_module_roles`, and opens a session), and `POST /api/auth/setup` — 404 whenever any `User` row exists; under `mock` it creates both the `idp_users` row and the `users` row with `irb_review:admin`; under `oidc` and `local` it 404s and the existing `BOOTSTRAP_ADMIN_EMAIL` path in `src/auth/bootstrap.py` handles first admin.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/ tests/mockidp/ -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/api/auth.py src/auth/bootstrap.py tests/auth/test_first_run.py
git commit -m "Send every role through the same door"
```

---

### Task 10: Granting and revoking vendor access

**Files:**
- Create: `src/api/admin/vendor.py`
- Modify: `src/api/admin/__init__.py`, `src/audit/redact.py`
- Test: `tests/auth/test_vendor_access_api.py`

**Interfaces:**
- Consumes: `SuperAdminGrant` (Task 2), `require_install_admin` (Task 5).
- Produces: `POST /api/admin/vendor/grant` (`{user_id, reason, duration}`), `POST /api/admin/vendor/revoke/{grant_id}`, `GET /api/admin/vendor/grants`.

- [ ] **Step 1: Write the failing test**

```python
# tests/auth/test_vendor_access_api.py
"""Vendor access is granted by the institution, bounded, and loud."""

import pytest

from auth.roles import Module, ModuleRole

ADMIN = {Module.IRB_REVIEW: ModuleRole.ADMIN}


@pytest.mark.parametrize("duration", ["1h", "8h", "7d"])
def test_the_allowed_durations_are_granted(client_factory, seeded_users, duration):
    c = client_factory(module_roles=ADMIN)
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "setup", "duration": duration},
    )
    assert resp.status_code == 201


def test_an_unbounded_duration_is_refused(client_factory, seeded_users):
    """There is no "never expires" option, at the API as well as the schema."""
    c = client_factory(module_roles=ADMIN)
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "setup", "duration": "forever"},
    )
    assert resp.status_code == 422


def test_a_reason_is_required(client_factory, seeded_users):
    c = client_factory(module_roles=ADMIN)
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "", "duration": "1h"},
    )
    assert resp.status_code == 422


def test_an_analyst_cannot_grant_vendor_access(client_factory, seeded_users):
    c = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    resp = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "setup", "duration": "1h"},
    )
    assert resp.status_code == 403


def test_granting_and_revoking_are_both_audited(client_factory, seeded_users):
    from db.models import AuditEvent
    from db.session import session_scope

    c = client_factory(module_roles=ADMIN)
    grant_id = c.post(
        "/api/admin/vendor/grant",
        json={"user_id": seeded_users["vendor"], "reason": "why", "duration": "1h"},
    ).json()["id"]
    c.post(f"/api/admin/vendor/revoke/{grant_id}")

    with session_scope() as s:
        kinds = [
            e.event_type
            for e in s.query(AuditEvent)
            .filter(AuditEvent.event_type.like("auth.superadmin%"))
            .all()
        ]
    assert "auth.superadmin_granted" in kinds
    assert "auth.superadmin_revoked" in kinds


def test_the_reason_reaches_the_audit_payload(client_factory, seeded_users):
    """An unexplained grant is exactly what a security reviewer looks for."""
    from db.models import AuditEvent
    from db.session import session_scope

    c = client_factory(module_roles=ADMIN)
    c.post(
        "/api/admin/vendor/grant",
        json={
            "user_id": seeded_users["vendor"],
            "reason": "migrating the corpus",
            "duration": "8h",
        },
    )
    with session_scope() as s:
        event = (
            s.query(AuditEvent)
            .filter_by(event_type="auth.superadmin_granted")
            .one()
        )
    assert event.payload["reason"] == "migrating the corpus"
```

Add a `seeded_users` fixture to `tests/conftest.py` returning `{"vendor": <user id>}` for a plain `User` row.

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_vendor_access_api.py -q`
Expected: FAIL — 404 on `/api/admin/vendor/grant`

- [ ] **Step 3: Write minimal implementation**

```python
# src/api/admin/vendor.py
"""Grant and revoke time-limited vendor access.

The durations are a bounded set, not a free-text field, for the same reason
`expires_at` is NOT NULL: an unbounded option is the one that gets chosen
under time pressure and never revisited.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from audit.log import record_event
from auth.dependency import AuthUser, require_install_admin
from db.models import SuperAdminGrant
from db.session import session_scope

router = APIRouter(prefix="/vendor", tags=["admin"])

_DURATIONS: dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "8h": timedelta(hours=8),
    "7d": timedelta(days=7),
}


class GrantRequest(BaseModel):
    user_id: str
    reason: str = Field(min_length=1)
    duration: Literal["1h", "8h", "7d"]


class GrantResponse(BaseModel):
    id: str
    user_id: str
    reason: str
    expires_at: datetime


@router.post("/grant", status_code=201, response_model=GrantResponse)
def grant(
    body: GrantRequest,
    current_user: Annotated[AuthUser, Depends(require_install_admin())],
) -> GrantResponse:
    expires = datetime.utcnow() + _DURATIONS[body.duration]
    with session_scope() as s:
        row = SuperAdminGrant(
            user_id=body.user_id,
            granted_by=current_user.id,
            reason=body.reason,
            expires_at=expires,
        )
        s.add(row)
        s.flush()
        payload = GrantResponse(
            id=row.id, user_id=row.user_id, reason=row.reason, expires_at=row.expires_at
        )
    record_event(
        event_type="auth.superadmin_granted",
        user_id=current_user.id,
        payload={
            "grant_id": payload.id,
            "granted_to": body.user_id,
            "reason": body.reason,
            "duration": body.duration,
        },
    )
    return payload


@router.post("/revoke/{grant_id}")
def revoke(
    grant_id: str,
    current_user: Annotated[AuthUser, Depends(require_install_admin())],
) -> dict[str, str]:
    with session_scope() as s:
        row = s.get(SuperAdminGrant, grant_id)
        if row is None:
            raise HTTPException(status_code=404)
        # Revoked, never deleted: the audit trail keeps the fact that vendor
        # access once existed, which is the question an auditor will ask.
        row.revoked_at = datetime.utcnow()
        target = row.user_id
    record_event(
        event_type="auth.superadmin_revoked",
        user_id=current_user.id,
        payload={"grant_id": grant_id, "granted_to": target},
    )
    return {"status": "revoked"}
```

Mount it on the install-wide `router` in `src/api/admin/__init__.py`. Add `grant_id`, `granted_to`, `reason`, `duration`, `path`, `method` to `REVIEWED_SAFE_KEYS` in `src/audit/redact.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/auth/test_vendor_access_api.py tests/audit/ -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/api/admin/vendor.py src/api/admin/__init__.py src/audit/redact.py tests/auth/test_vendor_access_api.py tests/conftest.py
git commit -m "Let an institution hand out vendor access, and take it back"
```

---

### Task 11: Mock IdP user management

**Files:**
- Create: `src/api/admin/mockidp.py`
- Modify: `src/api/admin/__init__.py`
- Test: `tests/mockidp/test_idp_admin.py`

**Interfaces:**
- Consumes: `src/mockidp/db.py` (Task 8), `require_install_admin` (Task 5).
- Produces: `GET /api/admin/mock-idp/users`, `POST /api/admin/mock-idp/users`, `DELETE /api/admin/mock-idp/users/{subject_id}`.

- [ ] **Step 1: Write the failing test**

```python
# tests/mockidp/test_idp_admin.py
"""Without this screen, preparing a demo means editing SQLite by hand --
which makes the mock a liability rather than an asset."""

import pytest

from auth.roles import Module, ModuleRole

ADMIN = {Module.IRB_REVIEW: ModuleRole.ADMIN}


def test_an_admin_can_add_a_directory_user(mock_idp_client_as_admin):
    resp = mock_idp_client_as_admin.post(
        "/api/admin/mock-idp/users",
        json={
            "email": "new@uni.test",
            "password": "pw",
            "display_name": "New",
            "groups": ["irb-analysts"],
        },
    )
    assert resp.status_code == 201
    listed = mock_idp_client_as_admin.get("/api/admin/mock-idp/users").json()
    assert [u["email"] for u in listed] == ["new@uni.test"]


def test_adding_a_directory_user_creates_no_app_user(mock_idp_client_as_admin):
    """The separation is the point: the app learns about a person only when
    they sign in and present claims."""
    from db.models import User
    from db.session import session_scope

    mock_idp_client_as_admin.post(
        "/api/admin/mock-idp/users",
        json={"email": "ghost@uni.test", "password": "pw", "groups": []},
    )
    with session_scope() as s:
        assert s.query(User).filter_by(email="ghost@uni.test").one_or_none() is None


def test_the_screen_is_absent_when_the_provider_is_not_mock(oidc_client_as_admin):
    """Shipping a way to mint directory users into a customer's deployment
    would be a hole, not a convenience."""
    assert oidc_client_as_admin.get("/api/admin/mock-idp/users").status_code == 404


def test_an_analyst_cannot_reach_it(client_factory):
    c = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    assert c.get("/api/admin/mock-idp/users").status_code == 403
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src .venv/bin/pytest tests/mockidp/test_idp_admin.py -q`
Expected: FAIL — 404 on `/api/admin/mock-idp/users`

- [ ] **Step 3: Write minimal implementation**

`src/api/admin/mockidp.py` — router under `/mock-idp`, mounted on the install-wide admin router, with a dependency that raises 404 whenever `get_auth_settings().provider != "mock"` so the whole surface is absent in a customer deployment.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src .venv/bin/pytest tests/mockidp/ -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/api/admin/mockidp.py src/api/admin/__init__.py tests/mockidp/test_idp_admin.py
git commit -m "Make preparing a demo directory a screen, not a SQLite session"
```

---

### Task 12: Frontend — one sign-in, module-aware nav, elevation banner

**Files:**
- Create: `frontend/src/api/roles.ts`, `frontend/src/components/ElevatedBanner.tsx`, `frontend/src/pages/admin/VendorAccessTab.tsx`
- Modify: `frontend/src/pages/SignInPage.tsx`, `frontend/src/pages/AdminPage.tsx`, `frontend/src/pages/LandingPage.tsx`
- Test: `frontend/src/pages/__tests__/SignInPage.test.tsx`, `frontend/src/components/__tests__/ElevatedBanner.test.tsx`

**Interfaces:**
- Consumes: `GET /api/auth/provider`, `GET /api/auth/me` (now returning `module_roles` + `is_super_admin`).
- Produces: TS types `Module = "irb_review" | "consent"`, `ModuleRole = "admin" | "analyst"`; hooks `useModuleRole(module)`, `useIsInstallAdmin()`.

- [ ] **Step 1: Write the failing test**

```tsx
// frontend/src/components/__tests__/ElevatedBanner.test.tsx
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ElevatedBanner } from "../ElevatedBanner";

describe("ElevatedBanner", () => {
  it("names who granted the access and when it ends", () => {
    // Vendor access to a system holding human-subjects data must never be
    // ambient. Someone looking at the screen should be able to tell.
    render(
      <ElevatedBanner
        grantedBy="dr.chen@uni.test"
        expiresAt="2026-09-04T17:00:00Z"
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("dr.chen@uni.test");
    expect(screen.getByRole("status")).toHaveTextContent(/expires/i);
  });

  it("renders nothing when the session is not elevated", () => {
    const { container } = render(<ElevatedBanner />);
    expect(container).toBeEmptyDOMElement();
  });
});
```

```tsx
// frontend/src/pages/__tests__/SignInPage.test.tsx
import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SignInPage } from "../SignInPage";
import { renderWithProviders } from "@/test/utils";

describe("SignInPage", () => {
  it("names the active provider", async () => {
    // A demo must not silently exercise a different path from the one that
    // ships, and the login screen is where that becomes visible.
    vi.spyOn(global, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ provider: "mock", setup_required: false })),
    );
    renderWithProviders(<SignInPage />);
    await waitFor(() =>
      expect(screen.getByTestId("active-provider")).toHaveTextContent("mock"),
    );
  });

  it("shows one sign-in action for every provider", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ provider: "oidc", setup_required: false })),
    );
    renderWithProviders(<SignInPage />);
    await waitFor(() =>
      expect(screen.getAllByRole("button", { name: /sign in/i })).toHaveLength(1),
    );
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx vitest run src/components/__tests__/ElevatedBanner.test.tsx src/pages/__tests__/SignInPage.test.tsx`
Expected: FAIL — cannot resolve `../ElevatedBanner`

- [ ] **Step 3: Write minimal implementation**

```tsx
// frontend/src/components/ElevatedBanner.tsx
interface Props {
  grantedBy?: string;
  expiresAt?: string;
}

/**
 * Vendor access must never be ambient. While a super-admin grant is live this
 * sits on every page, naming who granted it and when it lapses — so nobody,
 * including the vendor, forgets which hat they are wearing.
 */
export function ElevatedBanner({ grantedBy, expiresAt }: Props) {
  if (!grantedBy || !expiresAt) return null;
  return (
    <div role="status" className="bg-amber-100 px-4 py-2 text-sm text-amber-900">
      Vendor access is active — granted by {grantedBy}, expires{" "}
      {new Date(expiresAt).toLocaleString()}.
    </div>
  );
}
```

`frontend/src/api/roles.ts` exports the two union types and the two hooks reading `/api/auth/me`. `SignInPage` fetches `/api/auth/provider`, renders one button (redirecting to `/api/auth/login`) for `mock` and `oidc` and the username/password form only for `local`, and shows the provider name in a `data-testid="active-provider"` element. `AdminPage` gains a **Vendor access** tab, rendered only when `useIsInstallAdmin()`. `LandingPage` renders nav from the caller's `module_roles`.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npx vitest run && npm run typecheck`
Expected: PASS, no type errors

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "Show which door you came through, and whose hat you are wearing"
```

---

### Task 13: Full suite, and the docs that describe the old model

**Files:**
- Modify: `CLAUDE.md` (Auth section), `design.md` (revision history + auth section)
- Test: the whole suite

- [ ] **Step 1: Run the full suite**

Run: `PYTHONPATH=src .venv/bin/pytest -q`
Expected: PASS. Anything still constructing `AuthUser(role=...)` or asserting on `users.role` is a test that describes the retired model — update it to `module_roles={...}`.

- [ ] **Step 2: Run the frontend checks**

Run: `cd frontend && npm run typecheck && npx vitest run`
Expected: PASS

- [ ] **Step 3: Verify the migration against a populated database**

```bash
cp irb_explorer.db /tmp/premigration.db
DATABASE_URL=sqlite:////tmp/premigration.db PYTHONPATH=src .venv/bin/alembic upgrade head
DATABASE_URL=sqlite:////tmp/premigration.db PYTHONPATH=src .venv/bin/python -c "
from db.session import session_scope
from db.models import User, UserModuleRole
with session_scope() as s:
    users = s.query(User).count()
    roles = s.query(UserModuleRole).count()
print(f'{users} users -> {roles} module roles')
assert users == roles, 'every existing user must carry across'
"
```

Expected: every user carried across. **This is the step that catches a data migration that silently locks the customer out of their own install.**

- [ ] **Step 4: Update the docs that still describe the old model**

In `CLAUDE.md`, replace the "Auth: every API route is gated except healthz" section's role sentence with the three-tier per-module model and the router-level gate. In `design.md`, add a revision-history entry and update the auth section. Both must state the ask-4.3 reversal and its consequence, not just the new shape.

- [ ] **Step 5: Commit**

```bash
git add CLAUDE.md design.md tests/
git commit -m "Describe the identity model the code now has"
```

---

## Self-Review

**Spec coverage:**

| Spec section | Task |
|---|---|
| §1 decisions 1–6 | 1, 2, 3, 5, 6, 7 |
| §2 `users` loses `role` | 2, 6 |
| §2 `Module` enum | 1 |
| §2 `user_module_roles` | 2 |
| §2 `super_admin_grants` | 2, 3 |
| §2 migration behaviour | 2, 13 (step 3) |
| §3 provider seam | 7 |
| §3 role mapping outside providers | 7 |
| §3 provider selection | 7, 9, 12 |
| §4 mock IdP, own DB, real round trip | 8 |
| §4 user-management screen | 11 |
| §5 login and first run | 9, 12 |
| §6 super-admin elevation, per request | 3, 5, 10 |
| §6 audit events | 5 (`_used`), 10 (`_granted`/`_revoked`) |
| §6 banner | 12 |
| §9 router-level scoping | 5 |
| §10 structural tests | 5, 6 |
| §10 mock-IdP-unlocked coverage | 8, 9, 10, 11 |

**Not covered, and deliberately:** `auth.superadmin_expired` has no emitter — expiry is a clock fact, not an event anyone performs, and a background job existing only to log it would be the wrong shape. The `_used` event already tells an auditor when access was exercised, and `expires_at` tells them when it lapsed. **This is a deviation from spec §6, which lists four event types.** Fix the spec, not the code.

**Type consistency:** `Module`/`ModuleRole` (Task 1) are used unchanged in Tasks 2–12. `AuthUser.module_roles` (Task 4) is the shape every gate in Task 5 reads and every test in Task 6 constructs. `ExternalIdentity` (Task 7) is what Task 8's provider returns and Task 9's callback consumes. `require_install_admin()` and `require_module_admin(Module)` are called with parentheses everywhere — they are factories, not dependencies.
