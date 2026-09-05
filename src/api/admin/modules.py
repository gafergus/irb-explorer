"""Switch a module on, switch it off, and say which of the two facts is false.

**Who may use this: the system administrator.** The plan said super-admin,
which predates the tier — the vendor axis is time-limited setup and
diagnostics, not the institution's own purchasing decisions, and an
institution must not need the vendor on the phone to switch on a product it
bought. `require_any_module_admin` would be wrong in the other direction: this
surface names every module in the release, and "which products did this
institution buy" is exactly the fact `require_module_member`'s 404 exists to
keep from an admin of a different module.

**Two facts, reported separately.** `installed` is whether the code is here;
`enabled` is whether there is an entitlement row saying yes. An operator
debugging "why is Consent missing" needs to know which one is false, and a
single combined status is precisely what hides that. They also have different
fixes: one is a deployment, the other is a click.

**Uninstalling a bundled module is refused, not quietly redefined.**
`activation.uninstall` removes an installed pack's directory; a bundled
module's code ships inside the release and is still there, still discoverable,
afterwards. An endpoint that ran it anyway would report "uninstalled" for an
operation that only disabled the module — so this refuses with 409 and says
what to do instead (disable it; the code goes when the release does). Both
modules are bundled today, so today this endpoint always refuses. It is here
rather than absent because the pack case is real (`registry.installed_root`)
and a removal path discovered later is a removal path written in a hurry.

**Enabling takes effect at the next process start**, and the response says so.
`app.py` mounts `registry.active()` once at construction — discovery imports
code, and FastAPI has no supported unmount — so the entitlement is what
changes here and the mount follows on restart. Reported as a field rather than
left for a confused admin to discover by refreshing.

**No install-from-archive endpoint.** The plan routed one through
`mlpacks.store`, which needs a `PackSpec` — an id, a URL and a pinned SHA-256
from a release-managed catalog. No module pack format, catalog or checksum
exists yet, and an upload endpoint without one is an unverified-archive
install path into the process's own code. Deferred with the pack format
(plan Task 10's container path), not forgotten: `registry._installed_
descriptors` already discovers what such an installer would write.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from auth.dependency import AuthUser, get_current_user, require_system_admin
from auth.roles import Module
from modules.activation import activate, deactivate, uninstall
from modules.entitlement import current_version, is_enabled
from modules.registry import bundled_ids, discover

router = APIRouter(
    prefix="/modules",
    dependencies=[Depends(require_system_admin())],
)


class ModuleState(BaseModel):
    """One module, as two independent facts plus what to do about them."""

    id: str
    display_name: str
    #: Code present — bundled in this release or installed as a pack.
    installed: bool
    #: An entitlement row saying yes. False includes "nobody ever decided".
    enabled: bool
    #: Ships inside the release, so its code cannot be removed here.
    bundled: bool
    #: The installed pack's version, if it came from one. None for bundled.
    version: str | None


class EnableResult(BaseModel):
    state: ModuleState
    #: True whenever the entitlement changed: routes follow on restart.
    restart_required: bool


def _display_name(module: Module) -> str:
    """The descriptor's name, or the id for a module with no code here.

    A module nobody has the code for still has to appear in the list — that is
    the whole "installed: false" case — and it has no descriptor to ask.
    """
    descriptor = discover().get(module)
    return descriptor.display_name if descriptor else module.value


def _state(module: Module) -> ModuleState:
    return ModuleState(
        id=module.value,
        display_name=_display_name(module),
        installed=module in discover(),
        enabled=is_enabled(module),
        bundled=module in bundled_ids(),
        version=current_version(module),
    )


def _module_or_404(module_id: str) -> Module:
    """A module id this release knows, or 404.

    404 rather than 422: an id that is not in the enum names nothing this
    install could ever run, so there is no resource at that path.
    """
    try:
        return Module(module_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No module is called {module_id!r}.",
        ) from None


@router.get("", response_model=list[ModuleState])
def list_modules() -> list[ModuleState]:
    """Every module this release knows about, whether or not its code is here.

    Iterates the `Module` enum rather than `discover()`, deliberately: a module
    with no code must appear as `installed: false` rather than not appear at
    all, or the screen cannot tell "absent" from "off" — which is the one
    question it exists to answer.
    """
    return [_state(module) for module in Module]


@router.post("/{module_id}/enable", response_model=EnableResult)
def enable_module(
    module_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> EnableResult:
    """Run the module's migrations, then switch it on. 422 if code is absent.

    `activate` raises `ValueError` for a module with no code (the container
    operator who enabled Consent before deploying the image carrying it) and
    for a downgrade. Both are the caller's request being wrong about the world
    rather than a missing resource, so both are 422 carrying the reason
    verbatim — an operator needs to read "no code is installed" and go look at
    their deployment, not guess.
    """
    module = _module_or_404(module_id)
    was_enabled = is_enabled(module)
    try:
        activate(module, actor_id=current_user.id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return EnableResult(state=_state(module), restart_required=not was_enabled)


@router.post("/{module_id}/disable", response_model=EnableResult)
def disable_module(
    module_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> EnableResult:
    """Switch the module off. Touches no schema — its tables stay.

    Disabling is not retention: the data a determination relied on is still
    what explains it, and a module switched back on must find its records where
    it left them. `modules/activation.py` is where that rule is enforced and
    structurally tested.
    """
    module = _module_or_404(module_id)
    was_enabled = is_enabled(module)
    deactivate(module, actor_id=current_user.id)
    return EnableResult(state=_state(module), restart_required=was_enabled)


@router.delete("/{module_id}", response_model=EnableResult)
def uninstall_module(
    module_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> EnableResult:
    """Remove an installed pack's code. Refused for a bundled module.

    409 rather than a silent disable, because "uninstalled" reading as "the
    code is gone" is the misreading that matters and a bundled module's code
    is in the release. The refusal names the alternative, since an operator
    who reached for Remove wants the module to stop running and Disable does
    exactly that.
    """
    module = _module_or_404(module_id)
    if module in bundled_ids():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{module.value} ships inside this release, so its code cannot "
                "be removed here — an uninstall would only switch it off. "
                "Disable it instead; the code goes when the release does."
            ),
        )
    uninstall(module, actor_id=current_user.id)
    return EnableResult(state=_state(module), restart_required=True)
