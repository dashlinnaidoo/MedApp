from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./mediflow-dev.db"
    jwt_secret: str = "dev-only-secret-change-me-before-deploying"
    # Staff sessions time out automatically (spec section 9).
    access_token_minutes: int = 30
    cors_origins: str = "http://localhost:3000,http://localhost:8081"
    # "console" prints messages instead of sending them. Swap for a real
    # provider (e.g. Clickatell, BulkSMS) in production.
    sms_provider: str = "console"
    # Used to work out what "today" means for the queue and kiosk.
    practice_timezone: str = "Africa/Johannesburg"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
