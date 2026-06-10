"""Tests for telemetry.instance — stable opaque UUID4 instance identity."""
from __future__ import annotations

import uuid

import pytest

from settings.models import TelemetrySettings
from settings.store import SettingsGroup, get_group, set_group
from telemetry.instance import get_instance_id


class TestGetInstanceId:
    def test_returns_valid_uuid4(self) -> None:
        id1 = get_instance_id()
        # Must be parseable as a UUID without raising.
        parsed = uuid.UUID(id1)
        assert parsed.version == 4

    def test_stable_across_calls(self) -> None:
        """Two calls return the same value — persisted on first call."""
        id1 = get_instance_id()
        id2 = get_instance_id()
        assert id1 == id2

    def test_stable_after_reload(self) -> None:
        """Once persisted, re-reading via get_group returns same value."""
        id1 = get_instance_id()
        cfg = get_group(SettingsGroup.TELEMETRY)
        assert isinstance(cfg, TelemetrySettings)
        assert cfg.instance_id == id1

    def test_persists_via_settings_store_only(self) -> None:
        """instance_id is stored in the TelemetrySettings group, not elsewhere."""
        get_instance_id()  # ensure it is set
        cfg = get_group(SettingsGroup.TELEMETRY)
        assert isinstance(cfg, TelemetrySettings)
        assert cfg.instance_id is not None
        # Must be a valid UUID4 string
        parsed = uuid.UUID(cfg.instance_id)
        assert parsed.version == 4

    def test_does_not_overwrite_existing_instance_id(self) -> None:
        """If instance_id is already in the store, it is not regenerated."""
        fixed_id = "aaaaaaaa-bbbb-4ccc-dddd-eeeeeeeeeeee"
        cfg = get_group(SettingsGroup.TELEMETRY)
        assert isinstance(cfg, TelemetrySettings)
        set_group(SettingsGroup.TELEMETRY, cfg.model_copy(update={"instance_id": fixed_id}))

        returned = get_instance_id()
        assert returned == fixed_id
