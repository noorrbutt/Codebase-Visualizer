import json
from typing import Annotated, Self

from pydantic import field_validator, model_validator
from pathlib import Path
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    GROQ_API_KEY: str | None = None
    # Server-side only: keep this out of browser code and public routes.
    API_KEY: str | None = None
    TURNSTILE_SECRET: str | None = None
    # Default to a DB file placed inside the backend directory regardless of cwd.
    _default_db_path = Path(__file__).resolve().parent.parent / "codebase_visualizer.db"
    DATABASE_URL: str = f"sqlite:///{_default_db_path.as_posix()}"
    GITHUB_TOKEN: str | None = None
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_REQUIRED: bool | None = None
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"
    # NoDecode stops pydantic-settings from parsing the env value as JSON first, so both
    # "https://a.com,https://b.com" and '["https://a.com"]' reach the validator below.
    CORS_ORIGINS: Annotated[list[str], NoDecode] = ["http://localhost:5173", "http://localhost:3000"]
    RATE_LIMIT_REQUESTS_PER_MINUTE: int = 20
    ANALYZE_MAX_PER_HOUR: int = 120
    ANALYZE_MAX_PER_IP_PER_HOUR: int = 20
    ANALYZE_FORCE_MAX_PER_IP_PER_HOUR: int = 3
    MAX_REPO_FILES: int = 300
    MAX_CONCURRENT_REPO_ANALYSES: int = 5
    AUTO_ANALYZE_TOP_FILES: int = 5
    ANALYSIS_TIMEOUT_SECONDS: int = 240
    REPO_CACHE_TTL_SECONDS: int = 3600
    FORCE_REFRESH_MIN_AGE_SECONDS: int = 300
    TRUST_PROXY_HEADERS: bool = False
    # Number of trusted proxies appending to X-Forwarded-For; the client IP is the entry this many positions from the right.
    TRUSTED_PROXY_COUNT: int = 0
    # Number of seconds after which a repo lock is considered stale and may be reclaimed
    RECLAIM_LOCK_AFTER_SECONDS: int = 600
    AI_MAX_REQUESTS_PER_HOUR: int = 300
    AI_MAX_REQUESTS_PER_DAY: int = 1500
    AI_SUMMARY_RESERVED_HOURLY: int = 30
    AI_MAX_CLIENT_REQUESTS_PER_HOUR: int = 20
    AI_MAX_CLIENT_REQUESTS_PER_DAY: int = 60
    AI_AUTO_HOURLY_LIMIT: int = 60
    AI_AUTO_DAILY_LIMIT: int = 300

    @field_validator("DATABASE_URL", mode="after")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        # SQLAlchemy 2 only accepts the "postgresql://" scheme; hosted providers often issue "postgres://".
        if value.startswith("postgres://"):
            return "postgresql://" + value[len("postgres://"):]
        return value

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value):
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [origin.strip() for origin in text.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def set_redis_required_default(self) -> Self:
        if self.REDIS_REQUIRED is None:
            self.REDIS_REQUIRED = self.APP_ENV == "production"
        return self

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


settings = Settings()
