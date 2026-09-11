"""Per-user desktop configuration: the SME's own LLM key or offline choice.

Pure path/key helpers with no GUI imports, so both the bootstrap
(``desktop/main.py``) and the setup API (``api/desktop.py``) can use them.

The Anthropic key is stored in the per-user data dir (mode 0600), never in the
signed app bundle. Choosing "offline" writes a flag so the setup screen isn't
shown again. Applying to the environment lets ``config.get_settings()`` (which
reads env live) pick the key up for every LLM call.
"""

from __future__ import annotations

import os
from pathlib import Path

from data_dir import CURRENT_DATA_DIR_NAME, resolve_data_dir

#: The on-disk data directory name — a storage identifier, not the product
#: name. This comment used to claim VIA kept the pre-rename name so existing
#: installs would keep their key material and database. The intent was right
#: and the constant said otherwise; `data_dir.resolve_data_dir` is what now
#: makes it true, by finding whichever name a given machine actually has.
DATA_DIR_NAME = CURRENT_DATA_DIR_NAME


def data_dir() -> Path:
    base = resolve_data_dir()
    base.mkdir(parents=True, exist_ok=True)
    # Owner-only — this dir holds the API key + Fernet key + SQLite DB.
    try:
        base.chmod(0o700)
    except OSError:
        pass
    return base


def write_secret_file(path: Path, content: str) -> None:
    """Write a secret to ``path`` created 0600 atomically (no readable window)."""
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(content)


def _key_file() -> Path:
    return data_dir() / "anthropic.key"


def _offline_flag() -> Path:
    return data_dir() / "offline.flag"


def load_api_key() -> str | None:
    f = _key_file()
    if f.exists():
        key = f.read_text().strip()
        return key or None
    return None


def save_api_key(key: str) -> None:
    write_secret_file(_key_file(), key.strip())
    _offline_flag().unlink(missing_ok=True)


def set_offline() -> None:
    _offline_flag().write_text("offline")
    _key_file().unlink(missing_ok=True)


def is_offline() -> bool:
    return _offline_flag().exists()


def llm_configured() -> bool:
    """True once the SME has either supplied a key or chosen offline."""
    return load_api_key() is not None or is_offline()


def admin_exists() -> bool:
    """True once any user row exists (local-auth mode has exactly one:
    the admin created via the first-run setup screen). DB-backed, so this
    must only be called after migrations have run."""
    from auth.local import users_exist
    from db.session import SessionLocal

    with SessionLocal() as session:
        return users_exist(session)


def is_configured() -> bool:
    """True once first-run setup is fully complete: an admin account exists
    *and* the SME has chosen a key or offline mode."""
    return admin_exists() and llm_configured()


def apply_to_env() -> None:
    """Mirror the stored choice into process env for config.get_settings().

    A stored key enables the LLM stages (jurisdictional / triage / review /
    PHI verification). Offline (or unset) leaves de-id on Presidio only.
    """
    key = load_api_key()
    if key:
        os.environ["ANTHROPIC_API_KEY"] = key
        os.environ["PHI_LLM_VERIFICATION_ENABLED"] = "true"
    else:
        os.environ.pop("ANTHROPIC_API_KEY", None)
        os.environ["PHI_LLM_VERIFICATION_ENABLED"] = "false"
