"""Applies the ENVIRONMENT settings group onto process env at startup.

Desktop boot order (src/desktop/main.py): configure_environment() sets the
desktop defaults (including BRAND_ADMIN_ENABLED=true) *before* migrations
run, because app_settings doesn't exist yet. Once migrations have created
it, apply_environment_overrides_to_env() re-reads the admin's stored choice
(if any) and lets it win — so an Environment-tab edit actually survives the
next launch, not just the current process.
"""

from __future__ import annotations

import os

from .models import EnvironmentSettings
from .store import SettingsGroup, get_group


def apply_environment_overrides_to_env() -> None:
    cfg = get_group(SettingsGroup.ENVIRONMENT)
    assert isinstance(cfg, EnvironmentSettings)
    os.environ["BRAND_ADMIN_ENABLED"] = "true" if cfg.brand_admin_enabled else "false"
