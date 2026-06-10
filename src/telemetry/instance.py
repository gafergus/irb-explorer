"""Stable opaque instance identity for the telemetry (signal) subsystem.

The instance ID is a UUID4 string generated once and persisted in the
``TelemetrySettings`` group via the settings store. Subsequent calls return
the same value without DB writes.

Design: opaque — no hostname, IP, installation path, or any other
identifying information is embedded. The ID carries no meaning beyond
"this installation is distinct from that installation."
"""

from __future__ import annotations

import uuid

from settings.models import TelemetrySettings
from settings.store import SettingsGroup, get_group, set_group


def get_instance_id() -> str:
    """Return the stable opaque UUID4 instance identifier.

    On the first call the ID is generated and persisted into the
    ``TelemetrySettings`` group via the settings store (read/write through
    ``settings.store`` only — never touches the DB directly). Subsequent calls
    return the stored value without a write.

    Benign first-call race: two concurrent first calls may each generate a
    distinct UUID and issue a ``set_group`` write; whichever write lands last
    wins. The resulting ID remains a valid UUID4 and is stable from that point
    forward. This race is acceptable because ``get_instance_id`` is called only
    from operator-admin paths (export bundle generation), making concurrent
    first calls extremely unlikely in practice.
    """
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)

    if cfg.instance_id is not None:
        return cfg.instance_id

    new_id = str(uuid.uuid4())
    updated = cfg.model_copy(update={"instance_id": new_id})
    set_group(SettingsGroup.TELEMETRY, updated)
    return new_id
