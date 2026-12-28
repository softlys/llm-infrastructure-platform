"""Configuration is loaded once per app instance, never baked into the image."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: str = "sqlite+aiosqlite:///./gateway.db"
    redis_url: str | None = None
    mode: Literal["development", "production"] = "development"
    admin_email: str = "admin@example.test"
    admin_password: SecretStr | None = None
    bootstrap_file: Path = Path("data/bootstrap.txt")
    cors_origins: str = "http://localhost:3100,http://127.0.0.1:3100"
    allowed_backend_hosts: str = "localhost,127.0.0.1,llama,vllm,api.openai.com"
    timeout_seconds: int = Field(default=90, ge=1, le=1800)
    session_hours: int = Field(default=8, ge=1, le=168)
    max_concurrency: int = Field(default=16, ge=1, le=10000)
    max_body_bytes: int = Field(default=1048576, ge=1024, le=16 * 1024 * 1024)
    probe_seconds: int = Field(default=30, ge=5)
    otel_exporter_otlp_endpoint: str | None = None

    @property
    def hosts(self) -> list[str]:
        return [s.strip().lower() for s in self.allowed_backend_hosts.split(",") if s.strip()]

    @property
    def demo(self) -> bool:
        return self.mode == "development"

    @model_validator(mode="after")
    def check_secrets(self) -> "Settings":
        if self.admin_password and len(self.admin_password.get_secret_value()) < 12:
            raise ValueError("Set a 12+ character bootstrap password")
        if not self.demo and (
            not self.redis_url
            or not self.database_url.startswith("postgresql+asyncpg://")
            or not self.admin_password
        ):
            raise ValueError("Production requires Redis, PostgreSQL and ADMIN_PASSWORD")
        if "*" in self.cors_origins:
            raise ValueError("Set explicit CORS origins")
        return self
