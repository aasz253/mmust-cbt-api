from functools import lru_cache
from typing import List, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "MMUST CBT"
    api_v1_prefix: str = "/api"
    database_url: str = "sqlite:///./mmust_cbt.db"
    secret_key: str = "dev-only-secret-change-me-before-deployment"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    cors_origins: str = "http://localhost:3000"
    rate_limit_per_minute: int = 120
    login_rate_limit_per_minute: int = 10
    environment: str = "development"

    # Seed defaults are placeholders. Set real values in the environment.
    # Argon2 hash of the shared lecturer access code. When set, it overrides
    # the baked-in default hash in app.core.security.
    lecturer_shared_password_hash: Optional[str] = None
    # OpenRouter key for AI question generation (server-side only, never
    # exposed to the frontend). Set OPENROUTER_API_KEY in the environment.
    openrouter_api_key: Optional[str] = None
    openrouter_model: str = "meta/muse-ember-1.1:free"
    seed_lecturer_email: str = "onlinecats@asdo.co.ke"
    seed_lecturer_password: str = "change-me-lecturer-password"
    seed_student_password: str = "change-me-student-password"

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_driver(cls, value: str) -> str:
        if isinstance(value, str) and value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        if isinstance(value, str) and value.startswith("postgres://"):
            return value.replace("postgres://", "postgresql+psycopg://", 1)
        return value

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
