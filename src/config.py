import sys
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ProviderName = Literal[
    "anthropic_direct",
    "anthropic_bedrock",
    "anthropic_vertex",
    "openai_direct",
    "azure_openai",
]

AuthMode = Literal["oidc", "local", "disabled"]


class Settings(BaseSettings):
    """Process-level settings, loaded from environment."""

    model_config = SettingsConfigDict(
        # Frozen (PyInstaller) builds never read a bundled .env — the packaged
        # app reads config from the per-user data dir only (desktop/config_store.py
        # + the encrypted app_settings store), never from a file inside the
        # signed bundle. See tests/test_pyinstaller_spec.py.
        env_file=None if getattr(sys, "frozen", False) else ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(default="sqlite:///./irb_explorer.db")
    storage_dir: Path = Field(default=Path("./data"))

    # Fernet key encrypting the app_settings table. Generated once per
    # deployment via `Fernet.generate_key()`. Required for any code path that
    # reads or writes runtime config; the store fails loudly on first access
    # when it's missing rather than at process import (so tests and
    # auth-disabled dev mode can still load Settings()).
    settings_encryption_key: str | None = Field(default=None)

    # Auth dependency bypass — when False, /api/* routes use a stub dev user
    # (BOOTSTRAP_ADMIN_EMAIL or "dev@local") with admin role. Production
    # always sets True; only `make dev` flips it. Superseded by auth_mode
    # below; kept only as the fallback auth_mode resolves from when unset.
    auth_enabled: bool = Field(default=True)

    # Deployment shape, NOT "how is a request authenticated" — that question
    # now has exactly one answer, `AuthSettings.provider`, read through the
    # provider seam (see src/auth/dependency.py::get_current_user, which used
    # to branch on this and no longer does). Two things still depend on it:
    # "disabled" is the stub dev-user bypass (make dev / tests), and "local"
    # is how the process says it is the packaged desktop app — which is what
    # mounts /setup and /api/desktop/* (src/app.py) and what makes the
    # Anthropic-key controls appear in Admin -> Environment. Neither is a
    # statement about credentials. When unset, resolves from auth_enabled for
    # back-compat: True -> "oidc", False -> "disabled".
    auth_mode: AuthMode | None = Field(default=None)

    # On first OIDC sign-in matching this email, the user is auto-promoted
    # to admin (if no admin exists yet). Once any admin exists in the users
    # table, this is ignored.
    bootstrap_admin_email: str | None = Field(default=None)

    # Public hostname Caddy terminates TLS on and OIDC redirect URLs
    # resolve against (e.g. "irb.example.edu", no scheme).
    app_hostname: str = Field(default="localhost")

    # --- LLM provider credentials. Each hospital deployment sets only the ones
    # it uses; adapter constructors fail loudly when their required pieces are
    # missing.
    anthropic_api_key: str | None = Field(default=None)

    openai_api_key: str | None = Field(default=None)

    azure_openai_api_key: str | None = Field(default=None)
    azure_openai_endpoint: str | None = Field(default=None)
    azure_openai_api_version: str = Field(default="2024-10-21")

    # boto3's standard credential chain handles auth; only the region needs a
    # process-level setting (and even that falls through to AWS_REGION /
    # AWS_DEFAULT_REGION when unset).
    aws_region: str | None = Field(default=None)

    # GCP Vertex AI (Anthropic Claude offering). Authentication via the
    # standard GOOGLE_APPLICATION_CREDENTIALS env var / Application Default
    # Credentials chain; we only need project + region at the call site.
    gcp_project_id: str | None = Field(default=None)
    gcp_region: str | None = Field(default=None)

    # Per-purpose provider+model. The provider picks which adapter; the model
    # is provider-native (Anthropic model id, OpenAI model id, Azure
    # deployment name, Bedrock model id, or Vertex model id).
    phi_llm_verification_enabled: bool = Field(default=True)
    phi_verification_provider: ProviderName = Field(default="anthropic_direct")
    phi_verification_model: str = Field(default="claude-opus-4-6")

    # R1 — serve the React app's production build from FastAPI when True.
    # In dev the React app runs on Vite at :5173 and proxies /api to :8000.
    serve_frontend: bool = Field(default=False)

    # Feature flag for the /admin/brand wizard. The wizard router also
    # requires an install admin (require_install_admin) regardless of this
    # flag — this only controls whether the wizard is present at all, and is
    # checked first so a disabled wizard is a 404 rather than a 403.
    brand_admin_enabled: bool = False

    # Opt-in for the mock identity provider — the demo IdP with its own
    # directory, its own database, and no app auth in front of the endpoints
    # that mint directory users. `AuthSettings.provider` defaults to "mock"
    # because mock-OIDC IS the demo default; this flag is what stops an
    # install from reaching that path by omission. Without it,
    # `active_provider()` falls back to "local" (the offline desktop
    # credential) and `create_app` does not mount the mock IdP at all. A demo
    # sets one variable; a customer deployment cannot arrive there by not
    # configuring anything. Same shape as `brand_admin_enabled` above.
    mock_idp_enabled: bool = False

    @property
    def resolved_auth_mode(self) -> AuthMode:
        """Deployment shape. "oidc" here means only "not the desktop app and
        not auth-disabled" — it does not select a credential type."""
        if self.auth_mode is not None:
            return self.auth_mode
        return "oidc" if self.auth_enabled else "disabled"


def get_settings() -> Settings:
    return Settings()
