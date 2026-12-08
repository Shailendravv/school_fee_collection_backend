from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    """All that migrations need, so running them never requires the application's secrets."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    database_url_direct: str | None = None

    @property
    def migration_url(self) -> str:
        return self.database_url_direct or self.database_url


class Settings(DatabaseSettings):
    environment: Literal["local", "test", "preview", "production"] = "local"
    cors_origins: str = "http://localhost:3000"
    app_version: str = "dev"
    jwt_secret: SecretStr
    access_token_ttl_min: int = 15
    refresh_token_ttl_days: int = 7

    @field_validator("cors_origins")
    @classmethod
    def reject_wildcard(cls, value: str) -> str:
        if "*" in value:
            raise ValueError("CORS_ORIGINS must list exact origins, not a wildcard")
        return value

    @field_validator("jwt_secret")
    @classmethod
    def require_long_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        return value

    @property
    def cookie_secure(self) -> bool:
        # Local development is plain http; everywhere else is https.
        return self.environment != "local"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
