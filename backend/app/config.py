from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    ENVIRONMENT: str = "development"
    BOT_TOKEN: str = "123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ_12345678"
    TELEGRAM_WEBHOOK_SECRET: str = "dev_secret_token_12345"
    MINIAPP_URL: str = ""

    DATABASE_URL: str = "postgresql+asyncpg://barrio_user:barrio_pass@localhost:5432/barrio_db"
    SYNC_DATABASE_URL: str = "postgresql://barrio_user:barrio_pass@localhost:5432/barrio_db"
    REDIS_URL: str = "redis://localhost:6379/0"

    TIMEZONE: str = "America/Bogota"
    CURRENCY: str = "COP"

    PORT: int = 8000
    HOST: str = "0.0.0.0"

    GROQ_API_KEY: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
