"""Static configuration loaded from the environment. Import `settings` only."""
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process configuration. Runtime-tunable values live in the settings table."""

    model_config = SettingsConfigDict(env_prefix="CONDUCTOR_", extra="ignore")

    database_url: str = "sqlite+pysqlite:///./conductor.db"
    api_token: str = Field(default="dev-operator-token-change-me", min_length=16)
    runner_token: str = Field(default="dev-runner-token-change-me", min_length=16)
    ollama_url: str = "http://host.docker.internal:11434"
    ollama_model: str = "qwen2.5:7b"
    projects_mount: str = "/projects"
    host_projects_dir: str = ""
    console_dir: str = "/app/console"
    version_file: str = "/app/VERSION"
    seed_file: str = "/app/config/seed.json"
    scheduler_tick_seconds: float = 3.0

    @property
    def version(self) -> str:
        path = Path(self.version_file)
        return path.read_text(encoding="utf-8").strip() if path.exists() else "0.0.0"


settings = Settings()
