"""GET/PUT for each runtime-config group.

Read paths mask secret fields with "********" so the browser never sees a
stored credential. Write paths interpret secret fields that come back as
"********" (or empty string) as "leave unchanged" — that's how a form can
edit non-secret fields without re-entering the password.

All writes flow through src/settings/store.set_group, which emits
`settings.changed` audit events with field-name deltas only.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from auth.dependency import AuthUser, require_admin
from settings.models import (
    AuthSettings,
    LLMSettings,
    RetentionSettings,
    StorageSettings,
)
from settings.store import (
    SECRET_FIELDS,
    SettingsGroup,
    get_group,
    get_group_for_api,
    set_group,
)

router = APIRouter(prefix="/settings")


def _merge_secrets(
    incoming: BaseModel, existing: BaseModel
) -> BaseModel:
    """Replace "********" or empty secret fields on `incoming` with the
    stored value from `existing`. Returns a new model instance."""
    patch: dict[str, object] = {}
    for field in SECRET_FIELDS:
        if field not in type(incoming).model_fields:
            continue
        in_value = getattr(incoming, field, None)
        if in_value in (None, "", "********"):
            patch[field] = getattr(existing, field, None)
    if not patch:
        return incoming
    return incoming.model_copy(update=patch)


@router.get("/auth", response_model=dict)
def get_auth_settings() -> dict:
    return get_group_for_api(SettingsGroup.AUTH)


@router.put("/auth", response_model=dict)
def put_auth_settings(
    body: AuthSettings,
    current_user: Annotated[AuthUser, Depends(require_admin)],
) -> dict:
    existing = get_group(SettingsGroup.AUTH)
    merged = _merge_secrets(body, existing)
    assert isinstance(merged, AuthSettings)
    set_group(SettingsGroup.AUTH, merged, user_id=current_user.id)
    return get_group_for_api(SettingsGroup.AUTH)


@router.get("/storage", response_model=dict)
def get_storage_settings() -> dict:
    return get_group_for_api(SettingsGroup.STORAGE)


@router.put("/storage", response_model=dict)
def put_storage_settings(
    body: StorageSettings,
    current_user: Annotated[AuthUser, Depends(require_admin)],
) -> dict:
    existing = get_group(SettingsGroup.STORAGE)
    merged = _merge_secrets(body, existing)
    assert isinstance(merged, StorageSettings)
    set_group(SettingsGroup.STORAGE, merged, user_id=current_user.id)
    return get_group_for_api(SettingsGroup.STORAGE)


@router.get("/llm", response_model=LLMSettings)
def get_llm_settings() -> LLMSettings:
    cfg = get_group(SettingsGroup.LLM)
    assert isinstance(cfg, LLMSettings)
    return cfg


@router.put("/llm", response_model=LLMSettings)
def put_llm_settings(
    body: LLMSettings,
    current_user: Annotated[AuthUser, Depends(require_admin)],
) -> LLMSettings:
    set_group(SettingsGroup.LLM, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.LLM)
    assert isinstance(cfg, LLMSettings)
    return cfg


@router.get("/retention", response_model=RetentionSettings)
def get_retention_settings() -> RetentionSettings:
    cfg = get_group(SettingsGroup.RETENTION)
    assert isinstance(cfg, RetentionSettings)
    return cfg


@router.put("/retention", response_model=RetentionSettings)
def put_retention_settings(
    body: RetentionSettings,
    current_user: Annotated[AuthUser, Depends(require_admin)],
) -> RetentionSettings:
    # The model itself enforces ge=1095 — Pydantic rejects shorter windows
    # at request validation time, returning 422.
    set_group(SettingsGroup.RETENTION, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.RETENTION)
    assert isinstance(cfg, RetentionSettings)
    return cfg
