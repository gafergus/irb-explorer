from __future__ import annotations

import os
import shutil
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


#: Set to a Postgres URL to run the whole suite against Postgres instead of
#: SQLite. `make test-pg` sets it; CI sets it against a service container.
#:
#: The product targets both, and until 2026-08 only SQLite was ever exercised —
#: which meant the Postgres-specific code paths (notably the `SELECT ... FOR
#: UPDATE` branch in audit/chain.py) were reviewed but had literally never run.
#: "Ready" is not the same as "works".
PG_TEST_URL_ENV = "TEST_DATABASE_URL"


def _postgres_url() -> str | None:
    url = os.environ.get(PG_TEST_URL_ENV, "").strip()
    return url or None


def running_on_postgres() -> bool:
    return _postgres_url() is not None


#: Set alongside `TEST_DATABASE_URL` by the Postgres CI job. Turns "the suite
#: quietly ran on SQLite" into a failure instead of a green tick.
REQUIRE_PG_ENV = "REQUIRE_POSTGRES"


def pytest_configure(config: pytest.Config) -> None:
    """Refuse to run as SQLite when the caller said Postgres.

    `TEST_DATABASE_URL` is opt-in by absence: unset it, misspell it, or lose it
    to a shell that did not export it, and the suite falls back to SQLite and
    passes. In a job whose entire purpose is Postgres coverage that is the
    worst possible outcome — a required check reporting a pass it never
    performed, which is exactly what
    `tests/auth/test_upgrade_from_a_populated_install.py` did until 2026-09-05.
    """
    if os.environ.get(REQUIRE_PG_ENV, "").strip().lower() in ("", "0", "false"):
        return
    if not running_on_postgres():
        raise pytest.UsageError(
            f"{REQUIRE_PG_ENV} is set but {PG_TEST_URL_ENV} is empty — the "
            "suite would have run on SQLite and reported a Postgres pass."
        )


@pytest.fixture(scope="session")
def _pg_schema_ready() -> Iterator[None]:
    """Migrate the Postgres test database ONCE per session.

    Per-test migrations are the SQLite strategy and are fine there (a fresh
    file costs nothing). On Postgres, 21 migrations x 1200 tests is not a
    trade anyone would make, so the schema is built once and tables are
    truncated between tests instead.
    """
    url = _postgres_url()
    if url is None:
        yield
        return

    prev = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    from db.session import reset_engine

    reset_engine()
    _drop_everything(url)
    _apply_migrations()
    yield
    if prev is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = prev


def _drop_everything(url: str) -> None:
    """Start from nothing, so a stale schema cannot mask a broken migration."""
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()


def _truncate_all(url: str) -> None:
    """Empty every table between tests, preserving the migrated schema."""
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    with engine.begin() as conn:
        names = [
            row[0]
            for row in conn.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
                )
            )
        ]
        if names:
            quoted = ", ".join(f'public."{n}"' for n in names)
            conn.execute(text(f"TRUNCATE {quoted} RESTART IDENTITY CASCADE"))
        # Migration 0018 seeds the singleton chain head, and truncation removes
        # it. Restore it so every test starts from the state a freshly migrated
        # database is in — without this, `lock_head` takes its
        # "DB predating migration 0018" branch, which is not the code any real
        # deployment runs.
        conn.execute(
            text(
                "INSERT INTO audit_chain_head (id, head_hash, seq, updated_at) "
                "VALUES (1, :head, 0, CURRENT_TIMESTAMP) "
                "ON CONFLICT (id) DO UPDATE SET head_hash = :head, seq = 0"
            ),
            {"head": "0" * 64},
        )
    engine.dispose()


@pytest.fixture(scope="session")
def _migrated_template(tmp_path_factory: pytest.TempPathFactory) -> Path | None:
    """One migrated SQLite file per session, copied per test.

    The chain is 32 migrations and growing. Applying all of them to a fresh
    file for every test made migration replay most of the suite's runtime --
    the cost scaled with (tests x migrations) while the thing being tested did
    not. Alembic runs once here; each test gets a byte copy, which is a single
    file copy of a small database.

    Returns None under Postgres, where the existing truncate-between-tests
    path already avoids the replay.
    """
    if _postgres_url():
        return None
    template = tmp_path_factory.mktemp("irb-test-template") / "template.db"
    prev = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = f"sqlite:///{template}"
    try:
        from db.session import reset_engine

        reset_engine()
        _apply_migrations()
        reset_engine()
    finally:
        if prev is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev
    return template


@pytest.fixture(autouse=True)
def isolated_database(
    tmp_path_factory: pytest.TempPathFactory,
    _pg_schema_ready: None,
    _migrated_template: Path | None,
) -> Iterator[Path]:
    """Point every test at a clean database with all migrations applied.

    SQLite (default): a fresh file per test.
    Postgres (TEST_DATABASE_URL set): one migrated database, truncated between
    tests. Both give a test an empty schema; only the mechanism differs.

    Without this, tests pollute the developer's working irb_explorer.db and
    cross-contaminate each other. The fixture is autouse so we don't have to
    remember to opt in.
    """
    pg_url = _postgres_url()
    db_path = tmp_path_factory.mktemp("irb-test-db") / "test.db"
    storage_dir = tmp_path_factory.mktemp("irb-test-storage")

    prev_db_url = os.environ.get("DATABASE_URL")
    prev_storage = os.environ.get("STORAGE_DIR")
    prev_key = os.environ.get("SETTINGS_ENCRYPTION_KEY")
    prev_auth = os.environ.get("AUTH_ENABLED")
    os.environ["DATABASE_URL"] = pg_url or f"sqlite:///{db_path}"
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
    if pg_url:
        _truncate_all(pg_url)
    elif _migrated_template is not None:
        # Copy, do not replay: see _migrated_template.
        shutil.copyfile(_migrated_template, db_path)
    else:
        _apply_migrations()
    _seed_baseline_entitlement()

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


def _seed_baseline_entitlement() -> None:
    """Hand every test an install somebody has already set up.

    Migration 0032 seeds nothing and absence means OFF, so a freshly migrated
    database is an install NOBODY HAS RUN YET — no first admin, and therefore
    no entitlement. Since `app.py` mounts only what `registry.active()`
    returns, a suite left in that state would have every route test asking a
    fresh install for a product it has not switched on: `/api/studies` 404s,
    and so does IRB Review's whole admin surface. That is the correct answer to
    the question those tests are not asking.

    Real installs leave first run behind them — all three paths that mint the
    first administrator now call
    `modules.activation.ensure_first_run_entitlement` — so this fixture models
    an install AFTER first run, which is the state every test but one package's
    is about.

    `set_enabled` rather than `activate`, deliberately: `activate` writes a
    `module.enabled` audit row, and a suite that seeds one into every database
    would put a row nobody wrote in front of every audit test that counts them.

    `tests/modules/` clears this again (its own autouse fixture) — first run,
    entitlement and mounting are exactly that package's subject, and a seeded
    row would make its assertions vacuous.
    """
    from auth.roles import Module
    from modules.entitlement import set_enabled

    set_enabled(Module.IRB_REVIEW, enabled=True, actor_id=None)


def _apply_migrations() -> None:
    from alembic.config import Config

    from alembic import command

    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    # On `attributes`, not `set_main_option`: the latter is configparser and
    # interpolates `%`, which is the trap `env.py::database_url` exists to
    # close. A checkout under a directory containing a `%` would otherwise
    # fail every test in the suite with "invalid interpolation syntax".
    cfg.attributes["database_url"] = os.environ["DATABASE_URL"]
    command.upgrade(cfg, "head")


def ensure_submissions(*submission_ids: str) -> None:
    """Create Study + Submission rows for the given ids, if absent.

    `audit_events.submission_id` is a real foreign key. Tests used to record
    events against invented ids like "sub-1" and passed, because SQLite ships
    with foreign-key enforcement OFF and nothing turned it on. Running the
    suite against Postgres for the first time (2026-08-04) surfaced that as a
    wall of IntegrityErrors — and the fix was in product code
    (`PRAGMA foreign_keys=ON`), not here.

    Tests that want an audit event tied to a submission now have to have one.
    Cheap, and it means the fixtures describe a state the database would
    actually permit.
    """
    from db.models import Study, StudyStatus, Submission, SubmissionKind
    from db.session import SessionLocal

    with SessionLocal() as session:
        for submission_id in submission_ids:
            if session.get(Submission, submission_id) is not None:
                continue
            study = Study(
                title=f"fixture study for {submission_id}",
                pi_name="Fixture PI",
                status=StudyStatus.ACTIVE,
            )
            session.add(study)
            session.flush()
            session.add(
                Submission(
                    id=submission_id,
                    study_id=study.id,
                    kind=SubmissionKind.INITIAL,
                )
            )
        session.commit()


@pytest.fixture
def client_factory():
    """A TestClient whose caller holds exactly the roles you name.

    Overrides `get_current_user` rather than performing a login, so a role
    test is about the gate and not about the provider.

    `is_system_admin` is a separate keyword from `module_roles` on purpose,
    and defaults to False. It is the install-wide tier (`system_admins`), and
    it is not derivable from any set of module roles — a caller named here as
    `{IRB_REVIEW: ADMIN, CONSENT: ADMIN}` is NOT a system admin, which is the
    exact property `tests/auth/test_system_admin_scope.py` exists to hold.
    Because the override bypasses `to_auth_user`, this flag is what the
    request layer sees; a test that needs a real `system_admins` row (the
    grant/revoke endpoints, the last-admin guard) must write one as well.
    """
    from fastapi.testclient import TestClient

    from app import create_app
    from auth.dependency import AuthUser, get_current_user

    def _make(
        *,
        module_roles=None,
        is_system_admin=False,
        is_super_admin=False,
        user_id="test-user",
    ):
        app = create_app()
        user = AuthUser(
            id=user_id,
            subject_id=f"test:{user_id}",
            email=f"{user_id}@example.test",
            module_roles=module_roles or {},
            is_system_admin=is_system_admin,
            is_super_admin=is_super_admin,
        )
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app)

    return _make


@pytest.fixture
def seeded_users() -> dict[str, str]:
    """Real `users` rows for the people a role test talks about.

    `client_factory` overrides the auth dependency, so its caller need not
    exist in the database to be authenticated — but the rows those routes
    WRITE do have foreign keys (`super_admin_grants.granted_by`,
    `user_module_roles.user_id`), and SQLite runs with
    `PRAGMA foreign_keys=ON`. "admin" is seeded under `client_factory`'s
    default id so the common case — grant, as the default caller, to the
    vendor — has a real granter behind it.
    """
    from db.models import User
    from db.session import SessionLocal

    with SessionLocal() as session:
        admin = User(
            id="test-user",
            subject_id="test:test-user",
            email="test-user@example.test",
            role="user",
        )
        vendor = User(
            subject_id="test:vendor",
            email="vendor@example.test",
            role="user",
        )
        session.add_all([admin, vendor])
        session.commit()
        return {"admin": admin.id, "vendor": vendor.id}


@pytest.fixture
def settings_store():
    """Writes `AuthSettings` fields through `src/settings/store.py`.

    CLAUDE.md is explicit: `app_settings` is never touched directly (it's
    an encrypted column) -- `set_group`/`get_group` is the only sanctioned
    path, same as every other settings group. `model_copy(update=...)`
    rather than re-validating construction, deliberately: it lets
    `put_auth_provider("saml")` write a value outside the `Literal` without
    raising here, so the refusal the test wants to see happens in
    `active_provider()`, not in this fixture.
    """
    from settings.models import AuthSettings
    from settings.store import SettingsGroup, get_group, set_group

    class _SettingsStore:
        def put_auth_provider(self, name: str) -> None:
            current = get_group(SettingsGroup.AUTH)
            assert isinstance(current, AuthSettings)
            set_group(SettingsGroup.AUTH, current.model_copy(update={"provider": name}))

        def put_auth_group_map(self, mapping: dict[str, str]) -> None:
            current = get_group(SettingsGroup.AUTH)
            assert isinstance(current, AuthSettings)
            set_group(
                SettingsGroup.AUTH, current.model_copy(update={"group_map": mapping})
            )

    return _SettingsStore()


@pytest.fixture(autouse=True)
def _reset_run_progress():
    """Clear the in-process run registry between tests.

    `run_progress` deliberately keeps liveness in module-global state (a row
    count cannot tell a live run from one that died). That makes it the one
    piece of application state `isolated_database` does not reset, so a test
    that queues a run and never finishes it would leave the claim set and the
    next test's POST would 409 on it.
    """
    import run_progress

    run_progress.reset()
    yield
    run_progress.reset()


@pytest.fixture
def mock_idp_client(tmp_path, monkeypatch, settings_store):
    """A TestClient wired to the mock IdP, directory and all.

    Three things have to line up for the round trip to be real:
    `AuthSettings.provider` (which `active_provider()` reads, and which
    `create_app` reads to decide whether to mount the directory-minting
    routes), the group map (claims mean nothing without it), and the data
    dir -- the mock IdP keeps its own SQLite file there, so pointing it at
    `tmp_path` is what keeps one test's directory users out of the next
    test's directory.

    `AUTH_MODE` is deliberately NOT set. It used to be: the callback's
    `irb_session` cookie only authenticated under `AUTH_MODE=local`, so a
    mock login had to borrow the desktop app's env var to work at all. Task 9
    reconciled that -- `AuthSettings.provider` decides how identity arrives
    and `get_current_user` accepts the session any provider opened -- and the
    absence of that line here is what the reconciliation looks like from the
    outside. `AUTH_ENABLED=True` is set because `isolated_database` turns auth
    off for the suite at large; these tests are about auth, so they turn it
    back on.
    """
    from fastapi.testclient import TestClient

    from app import create_app
    from mockidp.db import reset_idp_engines
    from mockidp.server import reset_grants

    settings_store.put_auth_provider("mock")
    settings_store.put_auth_group_map(
        {"irb-analysts": "irb_review:analyst", "irb-admins": "irb_review:admin"}
    )
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "True")
    # The env opt-in without which `active_provider()` falls back to `local`
    # and `create_app` mounts nothing. A demo sets it; a deployment does not.
    monkeypatch.setenv("MOCK_IDP_ENABLED", "true")
    # Codes and tokens are process-global by design (a restart should
    # invalidate everything in flight), which makes them the one piece of
    # mock-IdP state `isolated_database` cannot reach. Cleared both sides so
    # a code minted in one test can never be spent in the next.
    reset_idp_engines()
    reset_grants()
    try:
        yield TestClient(create_app())
    finally:
        reset_idp_engines()
        reset_grants()


@pytest.fixture
def oidc_client(tmp_path, monkeypatch, settings_store):
    """A TestClient on the provider a real institution deploys.

    Nothing is stubbed at the IdP end because these tests never sign anyone
    in: what `oidc` needs to prove is what it *refuses* -- there is no
    first-run account creation, because the institution's directory already
    knows who everyone is and a locally-created account would be a second way
    in that the directory has never heard of.
    """
    from fastapi.testclient import TestClient

    from app import create_app

    settings_store.put_auth_provider("oidc")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "True")
    return TestClient(create_app())


def _as_system_admin(client):
    """Override `get_current_user` on an already-wired `TestClient`'s app so
    every request it makes is authenticated as the install's administrator.

    Composes rather than duplicating: `mock_idp_client` and `oidc_client`
    already do the real work of lining up the provider, the group map and
    the data dir, and the tests this backs (the mock-IdP directory API) are
    about that gate, not about signing in — the same reasoning
    `client_factory` documents for role tests generally. `TestClient.app` is
    the app instance the fixture built `create_app()` around, so overriding
    it here reaches the same app the client already talks to.

    Also seeds a real `users` row under the same id, the same reason
    `seeded_users` seeds one under `client_factory`'s default id: overriding
    the dependency authenticates a caller who need not exist in the
    database, but `audit_events.user_id_fk` is a real FK, and a route that
    writes it (as the mock-IdP admin routes do) needs a row to point at.
    """
    from auth.dependency import AuthUser, get_current_user
    from db.models import User
    from db.session import SessionLocal

    with SessionLocal() as session:
        session.add(
            User(
                id="test-admin",
                subject_id="test:test-admin",
                email="test-admin@example.test",
                role="user",
            )
        )
        session.commit()

    user = AuthUser(
        id="test-admin",
        subject_id="test:test-admin",
        email="test-admin@example.test",
        module_roles={},
        is_system_admin=True,
    )
    client.app.dependency_overrides[get_current_user] = lambda: user
    return client


@pytest.fixture
def mock_idp_client_as_admin(mock_idp_client):
    """`mock_idp_client`, with the caller already a system admin — for the
    mock-IdP directory API (operator/curl; there is no screen, see
    `src/api/admin/mockidp.py`), which lives behind `require_system_admin()`
    on top of `active_provider() == "mock"`."""
    return _as_system_admin(mock_idp_client)


@pytest.fixture
def oidc_client_as_admin(oidc_client):
    """`oidc_client`, with the caller already a system admin — used to prove
    the mock-IdP directory API is absent (404) under a real provider, not
    merely gated (403). The strongest caller in the system, deliberately: a
    404 for them cannot be mistaken for a permissions answer."""
    return _as_system_admin(oidc_client)
