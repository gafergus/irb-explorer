"""Admin API for optional ML packs — list, install (URL or local file), remove.

Mounted under ``/api/admin`` (admin-only). Two install paths:
- ``POST .../install`` downloads from the catalog URL (BackgroundTask).
- ``POST .../install-file`` installs from an archive the admin uploads (the
  offline / air-gapped path).
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    UploadFile,
)
from sqlalchemy.orm import Session

from audit.log import record_event
from auth.dependency import AuthUser, get_current_user, require_system_admin
from db.session import SessionLocal, get_session
from mlpacks.catalog import get_spec
from mlpacks.limits import MAX_ML_PACK_BYTES
from mlpacks.models import PackState
from mlpacks.store import (
    PackError,
    install_from_file,
    install_from_url,
    list_states,
    remove,
    state_for,
)
from uploads import UploadRejectedError, copy_capped

router = APIRouter(
    tags=["admin-mlpacks"],
    dependencies=[Depends(require_system_admin())],
)


def _require_spec(pack_id: str):
    spec = get_spec(pack_id)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"unknown ML pack {pack_id!r}")
    return spec


@router.get("/mlpacks", response_model=list[PackState])
def list_packs() -> list[PackState]:
    return list_states()


def _bg_install(pack_id: str) -> None:
    spec = get_spec(pack_id)
    if spec is None:
        return
    try:
        install_from_url(spec)
        event, payload = "mlpack.installed", {"pack": pack_id}
    except Exception as exc:  # noqa: BLE001
        event, payload = "mlpack.install_failed", {"pack": pack_id, "error": str(exc)[:200]}
    with SessionLocal() as s:
        record_event(event_type=event, payload=payload, session=s)
        s.commit()


@router.post("/mlpacks/{pack_id}/install", response_model=PackState, status_code=202)
def install_url(
    pack_id: str,
    background_tasks: BackgroundTasks,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> PackState:
    spec = _require_spec(pack_id)
    if not spec.url:
        raise HTTPException(status_code=409, detail="this pack has no download URL")
    if not spec.sha256:
        raise HTTPException(
            status_code=409,
            detail="URL install requires a pinned checksum; use 'Install from file' instead",
        )
    record_event(
        event_type="mlpack.install_started",
        user_id=user.email,
        user_id_fk=user.id,
        payload={"pack": pack_id, "source": "url"},
        session=session,
    )
    session.commit()
    background_tasks.add_task(_bg_install, pack_id)
    return state_for(spec)


@router.post("/mlpacks/{pack_id}/install-file", response_model=PackState)
async def install_file(
    pack_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> PackState:
    spec = _require_spec(pack_id)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".tar.gz") as tmp:
            tmp_path = Path(tmp.name)
            copy_capped(file.file, tmp, MAX_ML_PACK_BYTES, label="ML pack")
        install_from_file(spec, tmp_path)
    except (PackError, UploadRejectedError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    record_event(
        event_type="mlpack.installed",
        user_id=user.email,
        user_id_fk=user.id,
        payload={"pack": pack_id, "source": "file"},
        session=session,
    )
    session.commit()
    return state_for(spec)


@router.delete("/mlpacks/{pack_id}", response_model=PackState)
def delete_pack(
    pack_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
    session: Session = Depends(get_session),
) -> PackState:
    spec = _require_spec(pack_id)
    remove(spec)
    record_event(
        event_type="mlpack.removed",
        user_id=user.email,
        user_id_fk=user.id,
        payload={"pack": pack_id},
        session=session,
    )
    session.commit()
    return state_for(spec)
