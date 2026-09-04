"""settings.store — encrypted DB-backed runtime config.

Covers: round-trip through Fernet, defaults when no row exists, audit-event
shape (field names only — never values), wrong-key + missing-key failure
modes, secret-field masking for API consumers.
"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from db.models import AppSetting, AuditEvent
from db.session import SessionLocal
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
    reset_fernet_cache,
    set_group,
)


def test_get_group_returns_defaults_when_unset():
    auth = get_group(SettingsGroup.AUTH)
    assert isinstance(auth, AuthSettings)
    assert auth.mode == "authentik_bundled"
    assert auth.oidc_issuer is None
    assert auth.group_map == {}

    llm = get_group(SettingsGroup.LLM)
    assert isinstance(llm, LLMSettings)
    assert llm.provider == "anthropic_direct"
    assert llm.model == "claude-opus-4-6"

    retention = get_group(SettingsGroup.RETENTION)
    assert isinstance(retention, RetentionSettings)
    assert retention.originals_days == 1095
    assert retention.llm_blobs_days == 1095


def test_set_then_get_roundtrips_through_fernet():
    set_group(
        SettingsGroup.AUTH,
        AuthSettings(
            mode="direct_oidc",
            oidc_issuer="https://idp.example.edu",
            oidc_client_id="irb-app",
            oidc_client_secret="topsecret",
            group_map={"irb-directors": "irb_review:admin"},
        ),
    )
    auth = get_group(SettingsGroup.AUTH)
    assert isinstance(auth, AuthSettings)
    assert auth.mode == "direct_oidc"
    assert auth.oidc_issuer == "https://idp.example.edu"
    assert auth.oidc_client_secret == "topsecret"
    assert auth.group_map == {"irb-directors": "irb_review:admin"}


def test_stored_bytes_are_encrypted_not_plaintext():
    set_group(
        SettingsGroup.STORAGE,
        StorageSettings(
            backend="s3",
            s3_bucket="irb-blobs",
            s3_secret_access_key="hunter2",
        ),
    )
    with SessionLocal() as s:
        row = s.get(AppSetting, "storage")
        assert row is not None
        # Plain JSON would include the bucket and secret literals — encryption
        # makes that impossible.
        blob = bytes(row.value_encrypted)
        assert b"irb-blobs" not in blob
        assert b"hunter2" not in blob


def test_set_emits_audit_event_with_changed_field_names_only():
    set_group(
        SettingsGroup.STORAGE,
        StorageSettings(
            backend="s3",
            s3_bucket="b1",
            s3_access_key_id="k1",
            s3_secret_access_key="secret-value-that-should-never-be-logged",
        ),
        user_id="u-1",
    )
    with SessionLocal() as s:
        events = s.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "settings.changed")
        ).all()
    assert len(events) == 1
    ev = events[0]
    assert ev.user_id == "u-1"
    assert ev.payload["group"] == "storage"
    assert set(ev.payload["fields_changed"]) == {
        "backend",
        "s3_bucket",
        "s3_access_key_id",
        "s3_secret_access_key",
    }
    # The secret value must never leak into the audit log payload.
    assert "secret-value-that-should-never-be-logged" not in str(ev.payload)


def test_update_only_reports_changed_fields():
    set_group(
        SettingsGroup.LLM,
        LLMSettings(provider="anthropic_direct", model="claude-opus-4-6"),
    )
    set_group(
        SettingsGroup.LLM,
        LLMSettings(provider="openai_direct", model="claude-opus-4-6"),
    )
    with SessionLocal() as s:
        events = (
            s.scalars(
                select(AuditEvent)
                .where(AuditEvent.event_type == "settings.changed")
                .order_by(AuditEvent.timestamp)
            )
            .all()
        )
    assert events[-1].payload["fields_changed"] == ["provider"]


def test_get_group_for_api_masks_secrets():
    set_group(
        SettingsGroup.AUTH,
        AuthSettings(
            mode="direct_oidc",
            oidc_issuer="https://idp.example.edu",
            oidc_client_secret="topsecret",
        ),
    )
    masked = get_group_for_api(SettingsGroup.AUTH)
    assert masked["mode"] == "direct_oidc"
    assert masked["oidc_issuer"] == "https://idp.example.edu"
    assert masked["oidc_client_secret"] == "********"


def test_get_group_for_api_does_not_mask_empty_secret():
    """Don't show '********' for a field the operator hasn't set yet —
    that would falsely imply a value exists."""
    set_group(
        SettingsGroup.AUTH,
        AuthSettings(mode="direct_oidc", oidc_issuer="https://idp.example.edu"),
    )
    masked = get_group_for_api(SettingsGroup.AUTH)
    assert masked["oidc_client_secret"] is None


def test_set_group_with_wrong_model_type_raises():
    with pytest.raises(TypeError, match="expects AuthSettings"):
        set_group(SettingsGroup.AUTH, StorageSettings())  # type: ignore[arg-type]


def test_missing_encryption_key_raises_on_write(monkeypatch):
    """A write always encrypts, so a missing key has to fail loudly here.
    (Reads of unset groups return defaults without touching the key — see
    `test_missing_encryption_key_raises_on_read_of_existing_row` for that
    path.)"""
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", "")
    reset_fernet_cache()
    with pytest.raises(RuntimeError, match="SETTINGS_ENCRYPTION_KEY"):
        set_group(SettingsGroup.AUTH, AuthSettings(oidc_issuer="https://x"))


def test_missing_encryption_key_raises_on_read_of_existing_row(monkeypatch):
    set_group(SettingsGroup.AUTH, AuthSettings(oidc_issuer="https://x"))

    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", "")
    reset_fernet_cache()
    with pytest.raises(RuntimeError, match="SETTINGS_ENCRYPTION_KEY"):
        get_group(SettingsGroup.AUTH)


def test_wrong_encryption_key_raises_on_read(monkeypatch):
    set_group(SettingsGroup.AUTH, AuthSettings(oidc_issuer="https://x"))

    # Now switch to a different key without re-encrypting the existing row.
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", Fernet.generate_key().decode())
    reset_fernet_cache()

    with pytest.raises(RuntimeError, match="decryption failed"):
        get_group(SettingsGroup.AUTH)


def test_secret_fields_list_matches_model_definitions():
    """Tripwire: if someone renames a secret field in a model, the masking
    list must follow or the new value leaks to the browser."""
    auth_fields = set(AuthSettings.model_fields)
    storage_fields = set(StorageSettings.model_fields)
    assert "oidc_client_secret" in auth_fields
    assert "s3_secret_access_key" in storage_fields
    assert SECRET_FIELDS == {"oidc_client_secret", "s3_secret_access_key"}


def test_retention_settings_floor_at_three_years():
    """Regulatory minimum: 3 years (1095 days). Pydantic ge=1095 enforces it."""
    with pytest.raises(ValueError):
        RetentionSettings(originals_days=365)
    with pytest.raises(ValueError):
        RetentionSettings(llm_blobs_days=730)
