"""The whole catalogue of products, who may see it, and who may change it.

**Two routers, two rules, and the split is deliberate.**

- **Reading the list: any administrator** (`catalog_router`). It used to be
  system-admin-only, on the reasoning that the list reveals what the
  institution bought. That reasoning is now reversed by product decision:
  showing an administrator the modules they do *not* have is the point —
  it is how they learn the modules exist. Nothing on this surface is access:
  a module the institution does not have is not entitled, is therefore not in
  `registry.active()`, is therefore never mounted by `app.py`, and its
  endpoints 404 for everyone. `tests/modules/test_modules_api.py` asserts both
  halves of that sentence, because only one of them is obvious.
- **Changing anything: the system administrator** (`router`). Enabling a
  module IS the commercial control, and installing one puts executable code
  into the process. `require_any_module_admin` would be wrong for either.
  `require_super_admin` would be wrong in the other direction — the vendor
  axis is time-limited setup and diagnostics, and an institution must not need
  the vendor on the phone to switch on a product it bought.

**Three facts about what is TRUE, reported separately.** `installed` is
whether the code is here and not removed; `enabled` is whether an entitlement
row says yes; `availability` is whether anybody has ever decided about this
module at all. An operator debugging "why is Consent missing" needs to know
which one is false, and they have three different fixes: a deployment, a
click, and a purchase order. A single combined status is exactly what hides
that.

**And two more about what may be DONE, which makes five keys the screen reads
as facts.** `code_present` is `installed` before the removal marker, and it
differs from it only on a row an administrator removed. It is there because
"removed" is one word for two situations: a pack whose directory is gone and
needs the pack back, and a module whose code ships in the release and is one
click from running again. Without it the screen has to treat both as terminal,
and for IRB Review — which has no pack to reinstall from, only a release —
that made Remove a one-way door out of the product. `installable` is whether a
pack could be installed HERE at all: false for a catalog entry a later release
will carry, which is listed so the product can be announced and 404s at both
install endpoints, so an upload button on that row could only ever blame a
file that was fine. See `ModuleState.code_present`, `ModuleState.installable`
and `registry.present`.

**What this surface deliberately does NOT say.** No pricing, no customer data,
no internal identifier beyond the module id itself, and never the catalog's
download URL or checksum — `url_installable` is the one bit of that the screen
needs (may the Download button work?) and it is a bit, not a URL.
`test_the_list_leaks_nothing_beyond_name_description_and_availability` pins the
response's key set so a field cannot be added without somebody deciding to.

**Nothing here reports which modules ship inside the release.** It used to
(`bundled`), and the Remove button was hidden on the strength of it. Removal
now works for every module — see `activation.uninstall` — and whether a
module's code came from the release or from a pack is our release-engineering
detail, not a fact the institution has any use for.

**Enabling takes effect at the next process start**, and the response says so.
`app.py` mounts `registry.active()` once at construction — discovery imports
code, and FastAPI has no supported unmount — so the entitlement is what
changes here and the mount follows on restart.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from archives import ArchiveError
from audit.log import record_event
from auth.dependency import (
    AuthUser,
    get_current_user,
    require_any_module_admin,
    require_system_admin,
)
from auth.roles import Module
from db.session import get_session
from modules import ModuleDescriptor
from modules.activation import (
    ModuleMigrationError,
    activate,
    deactivate,
    refuse_downgrade,
    uninstall,
)
from modules.catalog import ModulePackSpec, get_spec, load_catalog, refresh_catalog
from modules.entitlement import current_version, entitlement_recorded, is_enabled
from modules.pack import install_module_pack, write_capped
from modules.registry import is_uninstalled, present

#: Reading the catalogue. Every administrator sees every module — see the
#: module docstring for why that is a decision rather than a leak.
catalog_router = APIRouter(
    prefix="/modules",
    dependencies=[Depends(require_any_module_admin())],
)

#: Changing what this install runs. The system tier, and only it.
router = APIRouter(
    prefix="/modules",
    dependencies=[Depends(require_system_admin())],
)


class ModuleState(BaseModel):
    """One module: three facts about what is true, two about what may be done."""

    id: str
    display_name: str
    #: Catalog copy. Marketing prose about the product, never customer data.
    description: str = ""
    #: Code present — bundled in this release or installed as a pack — and not
    #: removed by an administrator (`registry.is_uninstalled`).
    installed: bool
    #: Code reachable on this machine, whatever an administrator did about it
    #: (`registry.present`). Identical to `installed` on every row EXCEPT one
    #: somebody removed, and there it is the difference between two removals
    #: that look the same and are not: a pack's directory is gone and getting
    #: it back needs the pack, while a module whose code ships in the release
    #: is one click from running again.
    #:
    #: The screen needs this or it has to treat both as terminal — which is a
    #: dead end for the one module that has no pack to reinstall from. It is
    #: not the institution's business which of ours a module came from, and
    #: this does not tell them: it says whether the thing they just removed can
    #: be put back from here, which is the only part they can act on.
    code_present: bool
    #: An entitlement row saying yes. False includes "nobody ever decided".
    enabled: bool
    #: `owned` once anybody has decided about this module either way; otherwise
    #: `available` — offered, and this institution does not have it. Driven by
    #: the entitlement record rather than by code presence, because a bundled
    #: module's code is on every install including the ones that never bought
    #: it.
    availability: Literal["owned", "available"]
    #: The installed pack's version, if it came from one.
    version: str | None
    #: Whether a download exists AND the catalog pins its checksum. A bit, not
    #: a URL: a module is executable code, so an unpinned URL install is
    #: refused and the button must not be offered.
    url_installable: bool
    #: Whether a pack could be installed for this module HERE at all: the id
    #: names a module this release knows, and the catalog describes it. False
    #: for a catalog entry a later release will carry — listed so an
    #: administrator learns the product exists, and answered 404 by both
    #: install endpoints, which is what the screen must not offer a button for.
    installable: bool


class EnableResult(BaseModel):
    state: ModuleState
    #: True whenever the entitlement changed: routes follow on restart.
    restart_required: bool


class CatalogRefreshResult(BaseModel):
    module_count: int


def _display(spec: ModulePackSpec | None, descriptor: ModuleDescriptor | None, fallback: str) -> str:
    """The descriptor's name, else the catalog's, else the bare id.

    A module with no code here still has to appear — that is the whole
    `installed: false` case — and it has no descriptor to ask. A module in the
    catalog that this release has never heard of has no descriptor either, and
    the catalog is the only thing that can name it.
    """
    if descriptor is not None:
        return descriptor.display_name
    if spec is not None and spec.name:
        return spec.name
    return fallback


def _state(module_id: str, on_disk: dict[Module, ModuleDescriptor]) -> ModuleState:
    """One row. ``on_disk`` is `registry.present()`, passed in because it
    imports code and a list of N modules must not do that N times.

    `present()` rather than `discover()` so the removal marker is applied HERE,
    once, and both sides of it stay reportable. `discover()` has already thrown
    that away, and a screen built on it cannot tell "nobody deployed this" from
    "an administrator removed this" — which is the difference between a row
    that needs a pack and a row that needs a click.
    """
    spec = get_spec(module_id)
    try:
        module: Module | None = Module(module_id)
    except ValueError:
        # A catalog entry this release has never heard of. Offered, and not
        # installable here — `_module_or_404` refuses every write path for it.
        module = None
    descriptor = on_disk.get(module) if module else None
    recorded = entitlement_recorded(module) if module else False
    removed = bool(module and is_uninstalled(module))
    return ModuleState(
        id=module_id,
        display_name=_display(spec, descriptor, module_id),
        description=spec.description if spec else "",
        installed=descriptor is not None and not removed,
        code_present=descriptor is not None,
        enabled=is_enabled(module) if module else False,
        availability="owned" if recorded else "available",
        version=current_version(module) if module else None,
        url_installable=bool(spec and spec.url_installable),
        installable=module is not None and spec is not None,
    )


def _module_or_404(module_id: str) -> Module:
    """A module id this release knows, or 404.

    404 rather than 422: an id that is not in the enum names nothing this
    install could ever run, so there is no resource at that path. A catalog
    entry for a module a later release will carry is exactly that case — it is
    listed, and it is not installable here.
    """
    try:
        return Module(module_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No module is called {module_id!r}.",
        ) from None


def _require_spec(module_id: str) -> ModulePackSpec:
    spec = get_spec(module_id)
    if spec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"The module catalog has no entry for {module_id!r}.",
        )
    return spec


@catalog_router.get("", response_model=list[ModuleState])
def list_modules() -> list[ModuleState]:
    """Every module that exists, whether or not this institution has it.

    The union of the `Module` enum and the catalog, deliberately, and each half
    covers a gap in the other. Without the enum, a module with code and no
    catalog entry would vanish from the screen — which is what "off" looks
    like too, and telling those apart is what this screen is for. Without the
    catalog, a module the institution has not bought would never appear, and
    they would have no way to learn it exists.
    """
    on_disk = present()
    ids = [m.value for m in Module]
    ids += [spec.id for spec in load_catalog() if spec.id not in ids]
    return [_state(module_id, on_disk) for module_id in ids]


def _result(module: Module, *, changed: bool) -> EnableResult:
    return EnableResult(state=_state(module.value, present()), restart_required=changed)


def _activate_or_422(
    module: Module, *, actor_id: str, version: str | None = None
) -> None:
    """`activation.activate`, with its two refusals answered rather than raised.

    Both doors into activation come through here, because a failure mode
    handled at one of them and not the other is not handled.

    **Everything `activate` refuses is 422, and a failed migration is the
    reason this function exists.** `ValueError` is the request being wrong
    about the world — no code deployed, or a version older than what is
    recorded. `ModuleMigrationError` is a pack that will not apply, which used
    to leave here as an untyped exception and reach the client as a 500. That
    was untrue and expensive in the same breath: install → migrate → entitle
    means a failed migration leaves the module OFF and the app SERVING, so
    nothing broke — and "the server broke" is the one message that makes an
    operator escalate instead of fixing the pack they just built.

    `detail` is the exception verbatim, including alembic's own words. A
    generic message would drop the revision id, which is the only part of this
    the operator can act on.
    """
    try:
        activate(module, actor_id=actor_id, version=version)
    except (ModuleMigrationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@router.post("/{module_id}/enable", response_model=EnableResult)
def enable_module(
    module_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> EnableResult:
    """Run the module's migrations, then switch it on. 422 if either refuses.

    `activate` raises `ValueError` for a module with no code (the container
    operator who enabled Consent before deploying the image carrying it, and
    the administrator re-enabling a pack they uninstalled) and for a downgrade;
    `ModuleMigrationError` when the module's chain will not apply. All are the
    request being wrong about the world rather than a missing resource, and all
    are 422 carrying the reason verbatim — see `_activate_or_422`.
    """
    module = _module_or_404(module_id)
    was_enabled = is_enabled(module)
    _activate_or_422(module, actor_id=current_user.id)
    return _result(module, changed=not was_enabled)


@router.post("/{module_id}/disable", response_model=EnableResult)
def disable_module(
    module_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> EnableResult:
    """Switch the module off. Touches no schema — its tables stay.

    Disabling is not retention: the data a determination relied on is still
    what explains it, and a module switched back on must find its records where
    it left them.
    """
    module = _module_or_404(module_id)
    was_enabled = is_enabled(module)
    deactivate(module, actor_id=current_user.id)
    return _result(module, changed=was_enabled)


@router.delete("/{module_id}", response_model=EnableResult)
def uninstall_module(
    module_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> EnableResult:
    """Switch the module off and take its code away. Its tables stay.

    This used to answer 409 for a module whose code ships inside the release,
    on the grounds that "uninstalled" would be reporting a removal that did not
    happen. The refusal was the wrong half of a true observation: what the
    administrator asked for is "stop running this", and that is exactly what
    happens now — the module leaves discovery, nothing mounts, its endpoints
    404, and the screen says "not installed". Whether the bytes are still in
    the release is our detail, not theirs. See `activation.uninstall`.
    """
    module = _module_or_404(module_id)
    uninstall(module, actor_id=current_user.id)
    return _result(module, changed=True)


def _record_install(
    session: Session, *, user: AuthUser, spec: ModulePackSpec, source: str
) -> None:
    record_event(
        event_type="module.installed",
        user_id=user.email,
        user_id_fk=user.id,
        payload={"module": spec.id, "version": spec.version, "source": source},
        session=session,
    )
    session.commit()


def _install_then_activate(
    module: Module,
    spec: ModulePackSpec,
    *,
    archive: Path | None,
    user: AuthUser,
    session: Session,
) -> EnableResult:
    """Put the code down, then run `activate` — install, migrate, entitle.

    Both install routes land here and both hand the same `install_module_pack`
    gateway the same spec: this endpoint layer decides nothing about
    verification, which is the point of there being a gateway at all. `archive`
    present means the offline path; absent means download from the catalog,
    which the gateway refuses without a pinned checksum.

    The ordering is `activation.py`'s and is the whole design: nothing that can
    fail happens after the entitlement flips, so a failed migration leaves the
    module OFF rather than the app broken. Two different failures, two
    different answers: a bad archive is 422 from here (nothing was installed),
    and a migration that will not apply is 422 from `_activate_or_422` with the
    module still switched off and its code on disk, ready for a fixed pack —
    carrying alembic's own words, because the revision that refused is the only
    part of this the operator can do anything about.
    """
    source = "file" if archive is not None else "url"
    try:
        # Checked BEFORE the pack lands, not only inside `activate`. `activate`
        # refuses a downgrade too, but by then the older code would already be
        # on disk beside the newer schema — a refusal that had already done the
        # damage it exists to prevent.
        refuse_downgrade(module, spec.version or None)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    try:
        install_module_pack(spec, archive=archive)
    except (ArchiveError, OSError) as exc:
        # `OSError` covers `urllib.error.URLError` and everything under it: a
        # download that could not happen is the administrator's problem to see,
        # not a 500 in a log they cannot read. It is a different fault from a
        # bad archive, so it gets a different status — 502, because the failure
        # is at the far end of a URL the catalog named.
        record_event(
            event_type="module.install_failed",
            user_id=user.email,
            user_id_fk=user.id,
            payload={"module": spec.id, "source": source, "error": str(exc)[:500]},
            session=session,
        )
        session.commit()
        code = (
            status.HTTP_422_UNPROCESSABLE_ENTITY
            if isinstance(exc, ArchiveError)
            else status.HTTP_502_BAD_GATEWAY
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    _record_install(session, user=user, spec=spec, source=source)

    was_enabled = is_enabled(module)
    _activate_or_422(module, actor_id=user.id, version=spec.version or None)
    return _result(module, changed=not was_enabled)


@router.post("/{module_id}/install", response_model=EnableResult)
def install_module_from_url(
    module_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> EnableResult:
    """Download this module's pack from the catalog and switch it on.

    Synchronous, unlike the ML-pack equivalent, and for a reason: an ML pack
    runs to hundreds of megabytes and needs a progress bar, while a module pack
    is source code. What matters more here is that the administrator sees the
    outcome of the migration that follows the download, rather than a 202 and a
    card that later says "error".

    Refused without a pinned checksum — `modules/pack.py` is where that lives,
    and the refusal is an `ArchiveError` and therefore a 422.
    """
    module = _module_or_404(module_id)
    spec = _require_spec(module_id)
    return _install_then_activate(
        module, spec, archive=None, user=current_user, session=session
    )


@router.post("/{module_id}/install-file", response_model=EnableResult)
async def install_module_from_file(
    module_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> EnableResult:
    """Install from an archive the administrator already has — the offline path.

    The one place an unpinned pack is allowed, and only because there is no
    network in it to intercept: somebody carried this file to this machine. If
    the catalog DOES pin a checksum it is still verified, because an archive
    that disagrees with the published one is worth refusing whichever door it
    came through.
    """
    module = _module_or_404(module_id)
    spec = _require_spec(module_id)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".tar.gz") as tmp:
            tmp_path = Path(tmp.name)
            # Capped as it arrives, exactly like the URL path — see
            # `modules/pack.py::write_capped`. A plain `copyfileobj` here
            # would write whatever was sent, and the checksum that might have
            # refused it is computed from a file already on the disk. This is
            # also the door where an UNPINNED archive is allowed, so it is
            # the less-verified of the two, not the more.
            write_capped(file.file, tmp)
        return _install_then_activate(
            module, spec, archive=tmp_path, user=current_user, session=session
        )
    except ArchiveError as exc:
        # Only the cap reaches here; `install_module_pack`'s own
        # `ArchiveError` is already answered inside `_install_then_activate`
        # (with the `module.install_failed` audit row that belongs to it).
        # Nothing was installed, so there is nothing to record beyond the
        # refusal the caller is about to read.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@router.post("/catalog/refresh", response_model=CatalogRefreshResult)
def refresh_module_catalog(
    current_user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> CatalogRefreshResult:
    """Re-read the vendor's catalog, so a new module can be offered without a
    release. Validated before it replaces the cached copy — see
    `modules/catalog.py`. 422 when this install has no catalog URL at all,
    which is the air-gapped case and not an error worth a 500."""
    try:
        specs = refresh_catalog()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not fetch the module catalog: {exc}",
        ) from exc
    record_event(
        event_type="module.catalog_refreshed",
        user_id=current_user.email,
        user_id_fk=current_user.id,
        payload={"count": len(specs)},
        session=session,
    )
    session.commit()
    return CatalogRefreshResult(module_count=len(specs))
