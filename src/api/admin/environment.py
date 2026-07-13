"""Admin-editable environment settings — the in-app ".env" replacement.

Deliberately an allowlist, not a raw key/value editor: every field here is
typed and validated. Two different backing stores, for two different
reasons:

- Anthropic key / offline mode: still desktop/config_store.py's existing
  0600 file (unchanged mechanism, just newly reachable after first run) —
  one source of truth for that secret, not two. Desktop-only: 404s outside
  AUTH_MODE=local, since a server deploy's ANTHROPIC_API_KEY comes from real
  process env / container secrets, and this endpoint calling
  config_store.apply_to_env() would silently clobber that.
- Feature flags (brand_admin_enabled): the encrypted app_settings
  ENVIRONMENT group (settings/models.py), applied to process env on next
  launch by settings/environment.py. Mode-agnostic.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth.dependency import AuthUser, require_admin
from config import get_settings
from settings.models import EnvironmentSettings
from settings.store import SettingsGroup, get_group, set_group

router = APIRouter(prefix="/environment")


def _require_local_mode() -> None:
    if get_settings().resolved_auth_mode != "local":
        raise HTTPException(status_code=404, detail="not found")


@router.get("")
def get_environment() -> dict:
    cfg = get_group(SettingsGroup.ENVIRONMENT)
    assert isinstance(cfg, EnvironmentSettings)
    local_mode = get_settings().resolved_auth_mode == "local"
    result = {"brand_admin_enabled": cfg.brand_admin_enabled, "local_mode": local_mode}
    if local_mode:
        from desktop import config_store

        result["has_anthropic_key"] = config_store.load_api_key() is not None
        result["offline"] = config_store.is_offline()
    return result


class AnthropicKeyRequest(BaseModel):
    api_key: str


@router.put("/anthropic-key")
def put_anthropic_key(
    body: AnthropicKeyRequest,
    current_user: Annotated[AuthUser, Depends(require_admin)],
) -> dict:
    _require_local_mode()
    key = body.api_key.strip()
    if not key.startswith("sk-"):
        raise HTTPException(
            status_code=400,
            detail="That doesn't look like an Anthropic API key (should start with 'sk-').",
        )
    from desktop import config_store

    config_store.save_api_key(key)
    config_store.apply_to_env()
    return {"has_anthropic_key": True, "offline": False}


@router.post("/offline")
def post_offline(
    current_user: Annotated[AuthUser, Depends(require_admin)],
) -> dict:
    _require_local_mode()
    from desktop import config_store

    config_store.set_offline()
    config_store.apply_to_env()
    return {"has_anthropic_key": False, "offline": True}


@router.put("/flags")
def put_flags(
    body: EnvironmentSettings,
    current_user: Annotated[AuthUser, Depends(require_admin)],
) -> dict:
    set_group(SettingsGroup.ENVIRONMENT, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.ENVIRONMENT)
    assert isinstance(cfg, EnvironmentSettings)
    return {"brand_admin_enabled": cfg.brand_admin_enabled}
