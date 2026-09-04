"""The admin API surface, split by who owns each part of it.

**Where the access rule lives.** On the router, once, not on each route. A
route added to one of these files inherits its file's rule without anybody
remembering to decorate it — which is the difference between a rule and a
habit. `tests/auth/test_router_scoping.py` holds that line.

**Three routers, and the split is who the surface belongs to.**

- **The install** — settings, retention, signal, components, environment,
  vendor access, the system-admin list itself, and the mock IdP's directory.
  These belong to no module and each of them is, in effect, authority over
  every module's records: whoever sets the LLM provider decides where every
  protocol's text is sent, and whoever repoints the IdP can arrive as anyone.
  They ask for :func:`require_system_admin`.
- **A module** — the knowledge base, the learning loop, removed documents and
  the audit trail are IRB Review's own content, so they ask for admin of that
  module (:func:`require_module_admin(Module.IRB_REVIEW)`).
- **Staffing** — the Users screen is the one surface a module admin must
  reach without administering the install, because somebody has to be able to
  name their own module's analysts. It asks
  :func:`require_any_module_admin`, and `users.py::_must_administer` decides
  per module which rows the caller may actually touch.

**`require_install_admin` — "admin of ANY module" — is gone (2026-09-04),
renamed rather than redefined.** It was the gate on this file's install-wide
router, and three privilege escalations rode on it: a Consent-only admin
could export IRB Review's entire audit trail, map a directory group to
`irb_review:admin`, or repoint the install's IdP and sign in as the IRB
admin. The first was fixed by moving the audit trail to `irb_router`; the
other two by field-level gates inside `settings.py`. Patching instances did
not stop instances arriving, because the gate's *name* said install and its
meaning said module. What replaces it is a real tier — `system_admins`, a
row, granted and never derived — and the property that makes it worth having
is that holding `irb_review:admin` AND `consent:admin` is still not it.

**The audit trail moved across that line on 2026-09-04**, and it is the one
entry here whose placement was reconsidered rather than chosen. "Belongs to
no module" is a claim about *configuration*, and the audit trail is not
configuration — its payloads carry submission ids, filenames, PI names and
finding text, and a full export hands the lot over at once. Admin of *any*
module was therefore enough to export IRB Review's entire trail without
holding a role in IRB Review, which is a larger privilege than naming an IRB
Review analyst — something `users.py`'s `_must_administer` already refuses
the same person. See `audit.py`'s module docstring for the full reasoning,
the `OPEN-AUDIT-SCOPE` marker naming what a Consent launch still has to
decide, and `tests/auth/test_install_admin_scope.py`, which pins both
directions: what a Consent-only admin can still reach here, and what it can
no longer reach.

**The reviewer role is gone (2026-09-03).** SME ask 4.3 Q2 (2026-08-15) asked
whether the software should grow a subject-matter reviewer distinct from a
system administrator and answered "Yes"; the product owner reversed that once
the cost was put to them. What replaced it is not a demotion: role is now held
*in a module*, so "the IRB director or designee" is an IRB Review admin and
does not thereby administer Consent or the install. Existing reviewers map to
`irb_review:admin` (migration 0028).

The IRB router is a sibling of the install router rather than a child, and
that reasoning is unchanged by the rename: a FastAPI child router cannot
remove or loosen a dependency its parent declares, so nesting would silently
keep the stricter gate no matter what the child asked for.
"""

from fastapi import APIRouter, Depends

from auth.dependency import (
    require_any_module_admin,
    require_module_admin,
    require_system_admin,
)
from auth.roles import Module

from .audit import router as audit_router
from .documents import router as documents_router
from .environment import router as environment_router
from .kb import context_router as kb_context_router
from .kb import router as kb_router
from .learning import router as learning_router
from .mlpacks import router as mlpacks_router
from .mockidp import router as mockidp_router
from .retention import router as retention_router
from .settings import router as settings_router
from .signal import router as signal_router
from .system_admins import router as system_admins_router
from .users import router as users_router
from .vendor import router as vendor_router

#: Install-wide: settings, retention, signal, components, environment, vendor
#: access and the system-admin list. No module owns these, and each of them
#: is authority over every module's records in disguise. The audit trail used
#: to be on this list and is not any more; `users` used to be and is not
#: either — see the docstring above.
router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_system_admin())],
)
router.include_router(settings_router)
router.include_router(retention_router)
router.include_router(signal_router)
router.include_router(mlpacks_router)
router.include_router(environment_router)
#: Vendor access is granted BY the institution, so it is an institution-admin
#: surface, not a super-admin one: an elevation that can renew itself has no
#: expiry in practice.
router.include_router(vendor_router)
#: Who administers the install. Only a system admin may read or change it —
#: see `system_admins.py` for why the list is not published downward.
router.include_router(system_admins_router)
#: The mock IdP's own directory API (operator/curl; there is no screen —
#: see `mockidp.py`'s docstring). Gated a second time inside
#: `mockidp.py` (404 whenever the active provider is not the mock) — a
#: customer deployment must not ship a way to mint directory identities, and
#: this router being mounted unconditionally (like every other file here) is
#: exactly why that second gate lives on the router itself rather than on
#: whether it gets included.
router.include_router(mockidp_router)

#: Staffing. The one admin surface a module admin reaches without
#: administering the install: they have to be able to name their own module's
#: people. A sibling rather than a child of `router` for the same reason
#: `irb_router` is one — a FastAPI child cannot loosen a dependency its
#: parent declares, so nesting this would silently keep the system-admin gate
#: and lock every module admin out of the screen the split exists to preserve
#: for them.
staffing_router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_any_module_admin())],
)
staffing_router.include_router(users_router)

#: IRB Review's own admin surfaces. Same `/api/admin` prefix — the URL an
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
#: The audit trail: protocol content, so IRB Review's admin, not any admin.
#: See this module's docstring and `audit.py`'s for why it sits here.
irb_router.include_router(audit_router)

__all__ = ["irb_router", "router", "staffing_router"]
