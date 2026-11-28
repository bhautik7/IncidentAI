from typing import Literal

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
