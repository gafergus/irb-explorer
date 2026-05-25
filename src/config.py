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


class Settings(BaseSettings):
    """Process-level settings, loaded from environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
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
    # always sets True; only `make dev` flips it.
    auth_enabled: bool = Field(default=True)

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

    brand_admin_enabled: bool = False  # OPEN-B1 — gates /api/admin/brand/* until auth lands


def get_settings() -> Settings:
    return Settings()
