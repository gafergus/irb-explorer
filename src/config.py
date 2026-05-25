from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process-level settings, loaded from environment.

    Phase 1 only uses DATABASE_URL and STORAGE_DIR. ANTHROPIC_API_KEY is wired
    here so Phase 3 lands without revisiting config.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(default="sqlite:///./irb_explorer.db")
    storage_dir: Path = Field(default=Path("./data"))
    anthropic_api_key: str | None = Field(default=None)

    # Phase 3 — flips to False if institution rules LLM verification out.
    phi_llm_verification_enabled: bool = Field(default=True)
    phi_verification_model: str = Field(default="claude-sonnet-4-6")

    # R1 — serve the React app's production build from FastAPI when True.
    # In dev the React app runs on Vite at :5173 and proxies /api to :8000.
    serve_frontend: bool = Field(default=False)

    brand_admin_enabled: bool = False  # OPEN-B1 — gates /api/admin/brand/* until auth lands


def get_settings() -> Settings:
    return Settings()
