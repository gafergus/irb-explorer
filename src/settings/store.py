"""Encrypted DB-backed settings store.

One row per group in `app_settings`. Each row's `value_encrypted` is a Fernet
token over the group's Pydantic JSON. Reads return the model (or defaults if
unset); writes encrypt-and-persist and emit a `settings.changed` audit event
whose payload lists *which* field names changed — never their values.

The Fernet key comes from `SETTINGS_ENCRYPTION_KEY` (env var, surfaced on
`Settings.settings_encryption_key`). The store fails loudly on first access
when the key is missing — not at import time — so processes that never touch
settings (e.g. `make dev` with AUTH_ENABLED=False) still load.
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel

from audit.log import record_event
from config import get_settings
from db.models import AppSetting
from db.session import SessionLocal

from .models import (
    AuditSettings,
    AuthSettings,
    EnvironmentSettings,
    FeedbackSettings,
    KBSettings,
    LearningSettings,
    LLMSettings,
    ParsingSettings,
    RetentionSettings,
    StorageSettings,
    StyleSettings,
    TelemetrySettings,
)

if TYPE_CHECKING:
    pass


class SettingsGroup(StrEnum):
    AUTH = "auth"
    STORAGE = "storage"
    LLM = "llm"
    RETENTION = "retention"
    TELEMETRY = "telemetry"
    ENVIRONMENT = "environment"
    PARSING = "parsing"
    AUDIT = "audit"
    STYLE = "style"
    FEEDBACK = "feedback"
    KB = "kb"
    LEARNING = "learning"


_GROUP_MODELS: dict[SettingsGroup, type[BaseModel]] = {
    SettingsGroup.AUTH: AuthSettings,
    SettingsGroup.STORAGE: StorageSettings,
    SettingsGroup.LLM: LLMSettings,
    SettingsGroup.RETENTION: RetentionSettings,
    SettingsGroup.TELEMETRY: TelemetrySettings,
    SettingsGroup.ENVIRONMENT: EnvironmentSettings,
    SettingsGroup.PARSING: ParsingSettings,
    SettingsGroup.AUDIT: AuditSettings,
    SettingsGroup.STYLE: StyleSettings,
    SettingsGroup.FEEDBACK: FeedbackSettings,
    SettingsGroup.KB: KBSettings,
    SettingsGroup.LEARNING: LearningSettings,
}

# Fields the admin API must mask on read. Encryption is uniform regardless;
# this list only governs what we send back to the browser.
SECRET_FIELDS: frozenset[str] = frozenset(
    {
        "oidc_client_secret",
        "s3_secret_access_key",
    }
)


_fernet: Fernet | None = None


class SettingsEncryptionKeyMissing(RuntimeError):
    """SETTINGS_ENCRYPTION_KEY is unset when the store needed to encrypt or
    decrypt a row.

    A dedicated subclass (rather than a bare RuntimeError) so callers that
    want to degrade gracefully on *this specific* condition — e.g. the audit
    export route returning 503 instead of a bare 500 for redacted exports,
    see src/api/admin/audit.py — can catch it narrowly without also
    swallowing an unrelated RuntimeError such as a wrong-key decryption
    failure (still raised as plain RuntimeError below).
    """


def _get_fernet() -> Fernet:
    """Lazy, cached Fernet from SETTINGS_ENCRYPTION_KEY.

    Lazy so that processes that never touch settings (dev mode, isolated
    tests) don't fail at import. Cached so we don't reload the key on every
    read.
    """
    global _fernet
    if _fernet is not None:
        return _fernet
    key = get_settings().settings_encryption_key
    if not key:
        raise SettingsEncryptionKeyMissing(
            "SETTINGS_ENCRYPTION_KEY is not set. Generate one with:\n"
            "  python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\""
        )
    _fernet = Fernet(key.encode() if isinstance(key, str) else key)
    return _fernet


def reset_fernet_cache() -> None:
    """Test-only: drop the cached Fernet so a new key in env is picked up."""
    global _fernet
    _fernet = None


def encryption_key_available() -> bool:
    """Whether the store can encrypt/decrypt right now — asked, not risked.

    Exactly the condition ``_get_fernet()`` raises
    ``SettingsEncryptionKeyMissing`` on, exposed so a caller can *pre-flight*
    a feature that needs the key instead of discovering it by taking the
    exception. The audit export uses it for both halves of the same question
    (``GET /audit/export-capability`` disables the redacted option; the
    export route itself returns 503), so the button the UI greys out and the
    error the server would raise cannot drift apart.

    Read-only by construction: it builds the Fernet, which never touches the
    database and never writes a settings row.
    """
    try:
        _get_fernet()
    except SettingsEncryptionKeyMissing:
        return False
    return True


def get_group(group: SettingsGroup) -> BaseModel:
    """Decrypt and return the group's settings model.

    Returns the model's defaults if no row exists yet (first-run case).
    """
    model_cls = _GROUP_MODELS[group]
    with SessionLocal() as session:
        row = session.get(AppSetting, group.value)
        if row is None:
            return model_cls()
        try:
            decrypted = _get_fernet().decrypt(row.value_encrypted)
        except InvalidToken as exc:
            raise RuntimeError(
                f"app_settings[{group.value}] decryption failed — "
                f"wrong SETTINGS_ENCRYPTION_KEY?"
            ) from exc
        return model_cls.model_validate_json(decrypted)


def set_group(
    group: SettingsGroup,
    value: BaseModel,
    *,
    user_id: str | None = None,
) -> None:
    """Encrypt and persist a group, emitting `settings.changed` with the
    field-name delta (no values — those would defeat the encrypted column)."""
    model_cls = _GROUP_MODELS[group]
    if not isinstance(value, model_cls):
        raise TypeError(
            f"set_group({group.value}) expects {model_cls.__name__}, "
            f"got {type(value).__name__}"
        )

    previous = get_group(group)
    changed_fields = sorted(
        name
        for name in model_cls.model_fields
        if getattr(value, name) != getattr(previous, name)
    )

    encrypted = _get_fernet().encrypt(value.model_dump_json().encode())

    with SessionLocal() as session:
        row = session.get(AppSetting, group.value)
        if row is None:
            session.add(AppSetting(key=group.value, value_encrypted=encrypted))
        else:
            row.value_encrypted = encrypted
        record_event(
            event_type="settings.changed",
            user_id=user_id,
            payload={"group": group.value, "fields_changed": changed_fields},
            session=session,
        )
        session.commit()

    # Notify subsystems that cache built-up state from a group. Lazy imports
    # keep settings/ a leaf module — ingest/storage is allowed to depend on
    # settings, not the other way around.
    if group is SettingsGroup.STORAGE:
        from ingest.storage import reset_storage_backend

        reset_storage_backend()


def get_group_for_api(group: SettingsGroup) -> dict:
    """Read a group as a dict with secret fields masked.

    The admin API endpoints use this to render the form without leaking
    stored secrets to the browser. Writes use a separate path: empty-string
    secret fields are interpreted as "leave unchanged" so the operator can
    update non-secret fields without re-entering passwords.
    """
    value = get_group(group)
    data = value.model_dump()
    for field in SECRET_FIELDS:
        if data.get(field):
            data[field] = "********"
    return data
