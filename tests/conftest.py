from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
TESTS = REPO_ROOT / "tests"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
# tests/ after src/ so src packages shadow any same-named test helpers
if str(TESTS) not in sys.path:
    sys.path.append(str(TESTS))

FIXTURES = REPO_ROOT / "tests" / "fixtures"
PROTOCOLS = FIXTURES / "protocols"
APPLICATIONS = FIXTURES / "applications"


def fixture_or_skip(path: Path) -> Path:
    """Return the path if it exists, else skip the test.

    Lets us keep tests in CI even when fixture binaries are absent (they're
    gitignored). `make fixtures` populates them.
    """
    if not path.exists():
        pytest.skip(f"fixture missing: {path.relative_to(REPO_ROOT)} — run `make fixtures`")
    return path


@pytest.fixture
def bio300_pdf() -> Path:
    return fixture_or_skip(PROTOCOLS / "NCT04650555_BIO300.pdf")


@pytest.fixture(autouse=True)
def isolated_database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Point every test at a fresh SQLite file with all migrations applied.

    Without this, tests pollute the developer's working irb_explorer.db and
    cross-contaminate each other. The fixture is autouse so we don't have to
    remember to opt in.
    """
    db_path = tmp_path_factory.mktemp("irb-test-db") / "test.db"
    storage_dir = tmp_path_factory.mktemp("irb-test-storage")

    prev_db_url = os.environ.get("DATABASE_URL")
    prev_storage = os.environ.get("STORAGE_DIR")
    prev_key = os.environ.get("SETTINGS_ENCRYPTION_KEY")
    prev_auth = os.environ.get("AUTH_ENABLED")
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    os.environ["STORAGE_DIR"] = str(storage_dir)
    os.environ.setdefault("ANTHROPIC_API_KEY", "test-stub-key")
    # Default: existing route tests should not need to construct OIDC
    # tokens. Suites that exercise the auth machinery explicitly flip this
    # back to True via monkeypatch.
    os.environ["AUTH_ENABLED"] = "False"
    # Per-test Fernet key. The store's module-level cache is reset just
    # below so this key actually takes effect; tests that need a different
    # key (e.g. wrong-key decryption errors) monkeypatch + reset themselves.
    from cryptography.fernet import Fernet

    os.environ["SETTINGS_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    # Pydantic Settings reads .env in addition to process env; a developer's
    # local .env may disable the verifier. Force the flag on for tests that
    # exercise the verifier (those that need it off monkeypatch get_settings).
    prev_phi_flag = os.environ.get("PHI_LLM_VERIFICATION_ENABLED")
    os.environ["PHI_LLM_VERIFICATION_ENABLED"] = "True"

    # Reset cached engine + Fernet before applying migrations against the
    # new URL. The settings store may not be importable in every test
    # environment (e.g. before cryptography is installed) — be lenient.
    from db.session import reset_engine

    reset_engine()
    # The storage backend is module-level cached, same as the engine and the
    # Fernet key. Without this reset it keeps pointing at the FIRST test's
    # STORAGE_DIR for the whole session, so blobs written by a later test land
    # somewhere that test cannot read back.
    try:
        from ingest.storage import reset_storage_backend

        reset_storage_backend()
    except ImportError:
        pass
    try:
        from settings.store import reset_fernet_cache

        reset_fernet_cache()
    except ImportError:
        pass
    _apply_migrations()

    yield db_path

    reset_engine()
    try:
        from ingest.storage import reset_storage_backend

        reset_storage_backend()
    except ImportError:
        pass
    try:
        from settings.store import reset_fernet_cache

        reset_fernet_cache()
    except ImportError:
        pass
    if prev_db_url is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = prev_db_url
    if prev_storage is None:
        os.environ.pop("STORAGE_DIR", None)
    else:
        os.environ["STORAGE_DIR"] = prev_storage
    if prev_key is None:
        os.environ.pop("SETTINGS_ENCRYPTION_KEY", None)
    else:
        os.environ["SETTINGS_ENCRYPTION_KEY"] = prev_key
    if prev_phi_flag is None:
        os.environ.pop("PHI_LLM_VERIFICATION_ENABLED", None)
    else:
        os.environ["PHI_LLM_VERIFICATION_ENABLED"] = prev_phi_flag
    if prev_auth is None:
        os.environ.pop("AUTH_ENABLED", None)
    else:
        os.environ["AUTH_ENABLED"] = prev_auth


def _apply_migrations() -> None:
    from alembic.config import Config

    from alembic import command

    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(cfg, "head")
