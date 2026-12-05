"""Application settings, read from the environment and `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_URL = f"sqlite:///{(PROJECT_ROOT / 'data' / 'finsight.db').as_posix()}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_ignore_empty=True, extra="ignore"
    )

    app_env: str = "development"
    database_url: str = DEFAULT_DATABASE_URL
    # Optional. When set, Claude is asked to map unfamiliar column headers.
    anthropic_api_key: SecretStr | None = None
    llm_model: str = "claude-opus-5-5"


@lru_cache
def get_settings() -> Settings:
    return Settings()
