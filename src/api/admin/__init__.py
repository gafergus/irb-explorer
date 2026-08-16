"""Admin-only API surface, plus the one group a reviewer may reach.

Most routes here require the caller to have the `admin` role; non-admins get
403. Mount via `app.include_router(admin_router)`.

**Two gates, not one.** SME ask 4.3 Q2 (2026-08-15) asked whether the software
should grow a subject-matter reviewer role distinct from system administrator,
and answered "Yes." Until then the person who administered the software was
also the person who decided what the system was taught, how letters read, and
which of the institution's documents it may consult — at an IRB those are not
the same person, and the SME named the owner as "the IRB director or designee".

So the knowledge-base routes sit behind :func:`require_content_reviewer`
(reviewer OR admin) while everything else stays admin-only. They are mounted as
a sibling router rather than a child, because a FastAPI child router cannot
remove a dependency its parent declares — nesting them under the admin router
would keep the stricter gate no matter what the child asked for.

Ask 8.4 settled the other end and is why this stops at two: asked whether every
administrator should see every screen or whether finer roles were needed, the
answer was "No need for finer roles."
"""

from fastapi import APIRouter, Depends

from auth.dependency import require_admin, require_content_reviewer

from .audit import router as audit_router
from .environment import router as environment_router
from .kb import context_router as kb_context_router
from .kb import router as kb_router
from .learning import router as learning_router
from .mlpacks import router as mlpacks_router
from .retention import router as retention_router
from .documents import router as documents_router
from .settings import router as settings_router
from .signal import router as signal_router
from .users import router as users_router

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)
router.include_router(documents_router)
router.include_router(settings_router)
router.include_router(users_router)
router.include_router(retention_router)
router.include_router(signal_router)
router.include_router(mlpacks_router)
router.include_router(environment_router)
router.include_router(audit_router)
# Learning stays admin-only: SME ask 4.2 declined the feature, so there is
# nothing here for a reviewer to review. If it is ever re-enabled it moves to
# the reviewer router below with the rest of the shared-content surfaces.
router.include_router(learning_router)

#: Reviewer-or-admin. Same `/api/admin` prefix — the URL an operator types does
#: not change; only who may reach it does.
reviewer_router = APIRouter(
    prefix="/api/admin",
    tags=["admin", "reviewer"],
    dependencies=[Depends(require_content_reviewer)],
)
reviewer_router.include_router(kb_router)
reviewer_router.include_router(kb_context_router)

__all__ = ["reviewer_router", "router"]
