"""GET/PUT for each runtime-config group.

Read paths mask secret fields with "********" so the browser never sees a
stored credential. Write paths interpret secret fields that come back as
"********" (or empty string) as "leave unchanged" — that's how a form can
edit non-secret fields without re-entering the password.

All writes flow through src/settings/store.set_group, which emits
`settings.changed` audit events with field-name deltas only.

Governance note (telemetry): PUT /settings/telemetry accepts ONLY
``export_enabled``.  Consent fields (``data_rights_consent``,
``consent_recorded_by``, ``consent_recorded_at``, ``consent_clause_version``)
are settable exclusively via POST /api/admin/signal/consent, which writes the
required ``signal.consent_recorded`` audit event.  ``instance_id`` is written
only by ``telemetry.instance.get_instance_id`` on first call.  Requests that
include any of these protected fields are rejected with 422 (Pydantic
``extra="forbid"``).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from auth.dependency import AuthUser, get_current_user, require_install_admin
from settings.models import (
    AuthSettings,
    FeedbackSettings,
    KBSettings,
    LLMSettings,
    RetentionSettings,
    StorageSettings,
    TelemetrySettings,
)
from settings.store import (
    SECRET_FIELDS,
    SettingsGroup,
    get_group,
    get_group_for_api,
    set_group,
)

router = APIRouter(
    prefix="/settings",
    dependencies=[Depends(require_install_admin())],
)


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
    current_user: Annotated[AuthUser, Depends(get_current_user)],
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
    current_user: Annotated[AuthUser, Depends(get_current_user)],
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
    current_user: Annotated[AuthUser, Depends(get_current_user)],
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
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> RetentionSettings:
    # The model itself enforces ge=1095 — Pydantic rejects shorter windows
    # at request validation time, returning 422.
    set_group(SettingsGroup.RETENTION, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.RETENTION)
    assert isinstance(cfg, RetentionSettings)
    return cfg


class TelemetryExportToggle(BaseModel):
    """Narrow write model for PUT /settings/telemetry.

    Only ``export_enabled`` may be set here.  Consent fields and
    ``instance_id`` are governed by their own dedicated endpoints and are
    explicitly excluded; any request body that includes them is rejected with
    422 by Pydantic's ``extra="forbid"`` policy.
    """

    model_config = ConfigDict(extra="forbid")

    export_enabled: bool


@router.get("/telemetry", response_model=TelemetrySettings)
def get_telemetry_settings() -> TelemetrySettings:
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)
    return cfg


@router.put("/telemetry", response_model=TelemetrySettings)
def put_telemetry_settings(
    body: TelemetryExportToggle,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> TelemetrySettings:
    """Toggle ``export_enabled`` only.

    Consent fields are set exclusively via POST /api/admin/signal/consent.
    ``instance_id`` is written only by ``telemetry.instance.get_instance_id``.
    """
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)
    updated = cfg.model_copy(update={"export_enabled": body.export_enabled})
    set_group(SettingsGroup.TELEMETRY, updated, user_id=current_user.id)
    result = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(result, TelemetrySettings)
    return result

# --- Analyst feedback: dictation, and the steer cap -------------------------
#
# This group had no endpoint at all, which made both of its settings
# unreachable from the UI:
#
#   * `dictation_enabled` defaults off (SME ask 5.2 Q3 — the right default),
#     but with nothing to turn it on, dictation was off permanently. An
#     installed speech pack could never be used.
#   * `max_steer_rounds` was supposed to be admin-liftable: ask 4.1 settled on
#     a hard cap of 5 "that the institution can reverse and make unlimited in
#     the admin panel". The cap shipped; the panel did not.


@router.get("/feedback", response_model=FeedbackSettings)
def get_feedback_settings() -> FeedbackSettings:
    cfg = get_group(SettingsGroup.FEEDBACK)
    assert isinstance(cfg, FeedbackSettings)
    return cfg


@router.put("/feedback", response_model=FeedbackSettings)
def put_feedback_settings(
    body: FeedbackSettings,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> FeedbackSettings:
    # The model enforces the ceiling (0 = unlimited, else <= 5), so a request
    # asking for 12 rounds is a 422 rather than a silent clamp.
    set_group(SettingsGroup.FEEDBACK, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.FEEDBACK)
    assert isinstance(cfg, FeedbackSettings)
    return cfg


# --- Knowledge base: the switch that decides whether it is ever consulted ----
#
# Same shape of omission the feedback group had. Every field here defaults
# off — `enabled`, `retrieval_enabled`, and an empty `stages_enabled` — which
# is the right default for injecting one institution's practice into another's
# review. But with no endpoint, "off by default" was "off permanently": an
# admin could upload an SOP, watch it parse, chunk and embed, and
# `kb.retrieve` would still return [] on every check.
#
# Validation lives on KBSettings, not here, so `set_group` is held to the same
# rule — see settings.models.KBSettings._stages_must_be_retrievable.


@router.get("/kb", response_model=KBSettings)
def get_kb_settings() -> KBSettings:
    cfg = get_group(SettingsGroup.KB)
    assert isinstance(cfg, KBSettings)
    return cfg


@router.put("/kb", response_model=KBSettings)
def put_kb_settings(
    body: KBSettings,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> KBSettings:
    set_group(SettingsGroup.KB, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.KB)
    assert isinstance(cfg, KBSettings)
    return cfg
