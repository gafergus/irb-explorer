"""IRB Review, described where it already lives.

Not one file moves. The routers below are the same objects `api/` has always
defined and `app.py` has always mounted; this file only writes down which of
them belong to this product, so that the app can stop mounting them when the
module is off.

`migrations_dir` is None on purpose. IRB Review's tables — studies,
submissions, findings, determinations and the rest — were created by the CORE
alembic chain, migrations 0001 through 0031, and they always will have been.
Moving them into a module-owned chain would mean rewriting migration history
that has already run on live installs, which is a far larger risk than the
inconsistency of one bundled module owning no chain of its own.

The admin surface here is `irb_router` alone: the install-wide admin router
(settings, retention, vendor access, the system-admin list) belongs to no
module and must stay mounted with every module switched off, or an operator
who disabled everything would have no way to switch anything back on.
"""

from __future__ import annotations

from api.admin import irb_router as admin_irb_router
from api.determination import router as determination_router
from api.feedback import router as feedback_router
from api.jurisdictional import router as jurisdictional_router
from api.queue import router as queue_router
from api.review import router as review_router
from api.studies import router as studies_router
from api.submissions import router as submissions_router
from api.triage import router as triage_router
from auth.roles import Module
from modules import ModuleDescriptor, NavEntry

DESCRIPTOR = ModuleDescriptor(
    id=Module.IRB_REVIEW,
    display_name="IRB Review",
    routers=[
        submissions_router,
        studies_router,
        jurisdictional_router,
        triage_router,
        review_router,
        determination_router,
        feedback_router,
        queue_router,
        admin_irb_router,
    ],
    nav=[NavEntry(label="Studies", path="/studies")],
    migrations_dir=None,
)
