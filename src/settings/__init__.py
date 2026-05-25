"""Encrypted, DB-backed runtime configuration.

Three layers:

- src/settings/models.py defines the Pydantic group models (AuthSettings,
  StorageSettings, LLMSettings, RetentionSettings).
- src/settings/store.py persists each group as one Fernet-encrypted row in
  the `app_settings` table, and emits `settings.changed` audit events on
  every write.
- src/settings/store.py is the only public surface. No other module should
  read `app_settings` directly.

Process-level env vars (DATABASE_URL, SETTINGS_ENCRYPTION_KEY,
BOOTSTRAP_ADMIN_EMAIL, etc.) live in src/config.py and are not stored here.
"""

from .models import AuthSettings, LLMSettings, RetentionSettings, StorageSettings
from .store import SettingsGroup, get_group, reset_fernet_cache, set_group

__all__ = [
    "AuthSettings",
    "LLMSettings",
    "RetentionSettings",
    "SettingsGroup",
    "StorageSettings",
    "get_group",
    "reset_fernet_cache",
    "set_group",
]
