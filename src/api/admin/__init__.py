"""Admin-only API surface.

All routes here require the caller to have the `admin` role; non-admins
get 403. Mount via `app.include_router(admin_router)`; the router groups
sub-routers per concern (settings, users).
"""

from fastapi import APIRouter, Depends

from auth.dependency import require_admin

from .audit import router as audit_router
from .environment import router as environment_router
from .kb import context_router as kb_context_router
from .kb import router as kb_router
from .learning import router as learning_router
from .mlpacks import router as mlpacks_router
from .retention import router as retention_router
from .settings import router as settings_router
from .signal import router as signal_router
from .users import router as users_router

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)
router.include_router(settings_router)
router.include_router(users_router)
router.include_router(retention_router)
router.include_router(signal_router)
router.include_router(mlpacks_router)
router.include_router(environment_router)
router.include_router(audit_router)
router.include_router(kb_router)
router.include_router(kb_context_router)
router.include_router(learning_router)

__all__ = ["router"]
