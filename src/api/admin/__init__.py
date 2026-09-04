"""The admin API surface, split by who owns each part of it.

**Where the access rule lives.** On the router, once, not on each route. A
route added to one of these files inherits its file's rule without anybody
remembering to decorate it — which is the difference between a rule and a
habit. `tests/auth/test_router_scoping.py` holds that line.

**Two routers, not one, and the split is not admin-vs-reviewer.** It is
install-wide vs module-owned. Settings, users, retention, signal, components,
environment and audit belong to no module: an institution that bought only
Consent still has to configure its LLM provider and export its audit trail, so
these ask for admin of *something* (:func:`require_install_admin`). The
knowledge base, the learning loop and removed documents are IRB Review's own
content, so they ask for admin of that module
(:func:`require_module_admin(Module.IRB_REVIEW)`).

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

from auth.dependency import require_install_admin, require_module_admin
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
from .users import router as users_router
from .vendor import router as vendor_router

#: Install-wide: settings, users, retention, signal, components, environment,
#: audit, vendor access. No module owns these.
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
#: Vendor access is granted BY the institution, so it is an institution-admin
#: surface, not a super-admin one: an elevation that can renew itself has no
#: expiry in practice.
router.include_router(vendor_router)
#: The mock IdP's own directory admin screen. Gated a second time inside
#: `mockidp.py` (404 whenever the active provider is not the mock) — a
#: customer deployment must not ship a way to mint directory identities, and
#: this router being mounted unconditionally (like every other file here) is
#: exactly why that second gate lives on the router itself rather than on
#: whether it gets included.
router.include_router(mockidp_router)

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

__all__ = ["irb_router", "router"]
