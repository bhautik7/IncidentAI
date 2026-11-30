from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings. Values come from environment variables or a .env file.

    The .env file is read from the current directory. Run the app from backend/.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://incidentiq:incidentiq@localhost:5432/incidentiq"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    db_connect_timeout_seconds: float = 2.0
    readyz_timeout_seconds: float = 2.0
    host: str = "0.0.0.0"
    port: int = 8000
    github_token: str | None = None
    diff_max_files: int = Field(default=20, ge=1, le=300)
    diff_max_lines: int = Field(default=300, ge=10, le=20_000)
    diff_max_lines_per_file: int = Field(default=60, ge=5, le=5_000)
    # BYOK: the user's own OpenAI-compatible provider. No key = ranker only.
    llm_api_key: SecretStr | None = None
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    llm_max_redactions: int = Field(default=10, ge=0, le=1000)
    embedding_api_key: SecretStr | None = None
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_model: str = "text-embedding-3-small"
    # Slack incoming webhook. None = no alerts.
    slack_webhook_url: SecretStr | None = None
    slack_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    # Public URL of the UI, for the link in the Slack card. Empty = no link host.
    app_base_url: str = ""
