"""Application settings loaded from environment variables.

Uses pydantic-settings for type-safe, validated configuration.
All settings can be overridden via environment variables or a .env file.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration object for the entire application.

    Fields map 1-to-1 with environment variable names (case-insensitive).
    Computed fields derive connection URLs from their individual components
    so the app only ever builds URLs in one place.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App identity ─────────────────────────────────────────────
    app_name: str = "Lish OS"
    app_version: str = "0.1.0"
    app_env: Literal["development", "staging", "production"] = "development"
    log_level: str = "INFO"

    # ── Server ───────────────────────────────────────────────────
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    backend_workers: int = 1

    # ── PostgreSQL ───────────────────────────────────────────────
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "lishos"
    postgres_user: str = "lishos"
    postgres_password: str = "changeme"

    @computed_field  # type: ignore[misc]
    @property
    def database_url(self) -> str:
        """Async-compatible PostgreSQL connection URL."""
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    # ── Redis ────────────────────────────────────────────────────
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_password: str = "changeme"

    @computed_field  # type: ignore[misc]
    @property
    def redis_url(self) -> str:
        """Redis connection URL including password."""
        return f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}/0"

    # ── Ollama (AI runtime) ──────────────────────────────────────
    ollama_host: str = "ollama"
    ollama_port: int = 11434

    @computed_field  # type: ignore[misc]
    @property
    def ollama_base_url(self) -> str:
        """HTTP base URL for the Ollama API."""
        return f"http://{self.ollama_host}:{self.ollama_port}"

    # ── CORS ─────────────────────────────────────────────────────
    cors_origins: list[str] = Field(
        default=["http://localhost", "http://localhost:3000"],
        description="Allowed CORS origins. Extend for production domains.",
    )

    # ── GitHub (Sprint 19) ───────────────────────────────────────
    github_token: str = Field(
        default="",
        description=(
            "GitHub personal access token (classic) or fine-grained PAT. "
            "Required for GitHub Pull Request Engine operations. "
            "Set via GITHUB_TOKEN environment variable — never hard-code."
        ),
    )
    project_root: str = Field(
        default="",
        description=(
            "Absolute path to the default Git repository root. "
            "Used by GitManager and GitHubManager when no per-request path "
            "is supplied."
        ),
    )

    # ── Derived flags ────────────────────────────────────────────
    @property
    def is_production(self) -> bool:
        """True when running in the production environment."""
        return self.app_env == "production"

    @property
    def is_development(self) -> bool:
        """True when running in the development environment."""
        return self.app_env == "development"


@lru_cache
def get_settings() -> Settings:
    """Return a cached singleton Settings instance.

    The cache is populated on first call and reused for the lifetime of
    the process, preventing repeated .env file parsing.
    """
    return Settings()
