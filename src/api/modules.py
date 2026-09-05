"""What this install runs, as seen by the person asking.

**Nav is server data, and this is the endpoint.** The frontend used to hold
its own map of which modules exist and where each one's console lives
(`MODULE_ROUTES` in `frontend/src/api/roles.ts`), and build nav from the
caller's `module_roles` against it. That map could only ever answer half the
question: it knew nothing about entitlement, so an analyst holding a role in a
module the institution had switched off was offered a link to a route that
404s. Worse in principle than in practice — a frontend list of modules is a
client-side claim about access, and the moment it disagrees with the server it
is a lie in one direction or the other.

So the descriptor's `nav` (`modules/__init__.py::NavEntry`) is the only list,
`registry.active()` decides which descriptors are consulted, and this endpoint
narrows that to the modules THIS caller may enter. Three facts, each answered
by the layer that owns it.

**Filtered per caller, not merely listed.** `AuthUser.has_module` is the same
question `require_module_member` asks at the module's own routes, including
its waterfall for the system administrator — so a nav entry appears exactly
when the route behind it would answer. Hiding a link is not a security
control (the module's routes gate themselves regardless); showing one the
server would refuse is a broken product.

Core, not a module: it has to answer for a caller whose every module is
switched off, which is precisely the caller who most needs to know that.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from auth.dependency import AuthUser, get_current_user
from modules.registry import active

router = APIRouter(
    prefix="/api/modules",
    tags=["modules"],
    dependencies=[Depends(get_current_user)],
)


class NavItem(BaseModel):
    """One destination a module contributes to the app's navigation."""

    label: str
    path: str


class ModuleSummary(BaseModel):
    """A module this caller may enter, and where it takes them.

    No `enabled` field: everything here is enabled, because a module that is
    not does not appear. The admin surface (`api/admin/modules.py`) is where
    presence, entitlement and availability are shown separately — including
    the modules the institution has not bought, which it names deliberately.
    That surface still requires an admin role somewhere; this one is what an
    analyst gets, and it is destinations only.
    """

    id: str
    display_name: str
    nav: list[NavItem]


@router.get("", response_model=list[ModuleSummary])
def list_modules(
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> list[ModuleSummary]:
    """The active modules this caller holds a role in, with their nav."""
    return [
        ModuleSummary(
            id=module.value,
            display_name=descriptor.display_name,
            nav=[NavItem(label=entry.label, path=entry.path) for entry in descriptor.nav],
        )
        for module, descriptor in sorted(active().items(), key=lambda kv: kv[0].value)
        if current_user.has_module(module)
    ]
