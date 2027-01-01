"""Application settings, read from environment variables."""

from enum import StrEnum
from functools import lru_cache
from typing import Annotated

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    environment: Environment = Environment.DEVELOPMENT
    # SecretStr because the URL embeds the database password: repr() and logs show ****.
    database_url: SecretStr
    # The MCP server behind the gateway, and the secret that proves calls come from the gateway.
    tool_server_url: AnyHttpUrl
    tool_server_token: SecretStr = Field(min_length=32)
    # Names of tool arguments that hold paths. Policies can only see paths listed here.
    path_arguments: Annotated[list[str], NoDecode] = ["path", "directory"]
    log_level: str = "INFO"
    # Comma-separated list of browser origins allowed to call the API.
    cors_origins: Annotated[list[str], NoDecode] = []
    session_ttl_hours: int = Field(default=8, ge=1, le=168)
    # How long a held call waits for a decision before it can no longer be approved.
    approval_ttl_minutes: int = Field(default=60, ge=1, le=10_080)
    # Creates the first administrator on startup when no admin exists yet.
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: SecretStr | None = None

    @field_validator("database_url")
    @classmethod
    def _use_psycopg_driver(cls, value: SecretStr) -> SecretStr:
        """Accept the plain URLs that Neon and Render hand out."""
        scheme, separator, rest = value.get_secret_value().partition("://")
        if not separator or scheme not in {"postgres", "postgresql", "postgresql+psycopg"}:
            raise ValueError("must be a postgresql:// URL")
        return SecretStr(f"postgresql+psycopg://{rest}")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("path_arguments", mode="before")
    @classmethod
    def _split_names(cls, value: object) -> object:
        if isinstance(value, str):
            return [name.strip() for name in value.split(",") if name.strip()]
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> "Settings":
        if "*" in self.cors_origins:
            raise ValueError("CORS_ORIGINS must list exact origins, not *")
        if (self.bootstrap_admin_email is None) != (self.bootstrap_admin_password is None):
            raise ValueError("set both BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD, or none")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
