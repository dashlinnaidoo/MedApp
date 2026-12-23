from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # "production" refuses to start with settings meant for trying the app out
    # (see startup.py), and never shows sign-in codes on screen or in the log.
    environment: Literal["development", "production"] = "development"
    database_url: str = "sqlite:///./mediflow-dev.db"
    jwt_secret: str = "dev-only-secret-change-me-before-deploying"
    # Staff sessions time out automatically (spec section 9).
    access_token_minutes: int = 30
    cors_origins: str = "http://localhost:3000,http://localhost:8081"
    # Also allow the website when it's opened from another device on the same
    # Wi-Fi (http://192.168.x.x:3000 and so on), so phones and tablets work
    # without editing CORS_ORIGINS each time the computer's address changes.
    # Turn off in production, where the website has a fixed https address.
    cors_allow_lan: bool = True
    # "console" prints messages instead of sending them. Swap for a real
    # provider (e.g. Clickatell, BulkSMS) in production.
    sms_provider: str = "console"
    # Phone notifications: "expo" sends them through Expo's push service,
    # "console" only prints them.
    push_provider: str = "expo"
    # Run the timed jobs (reminders, overdue tasks) inside the API. Several
    # servers can all leave this on: each job is claimed by one of them.
    run_jobs: bool = True
    # Reading medical aid cards: "claude" sends the card photo to Claude to
    # read the scheme, plan and member number, "off" turns this off (staff and
    # patients then type the details). Credentials come from ANTHROPIC_API_KEY
    # here or in the environment, or from `ant auth login`.
    card_reader: str = "claude"
    anthropic_api_key: str | None = None
    # The address patients' phones use to reach this API. Calendar links in
    # reminders point here, e.g. https://api.yourpractice.co.za
    public_api_url: str = "http://localhost:8000"
    # The address of the website patients open. Links to get ready for a visit
    # point here, e.g. https://www.yourpractice.co.za
    public_web_url: str = "http://localhost:3000"
    # Used to work out what "today" means for the queue and kiosk.
    practice_timezone: str = "Africa/Johannesburg"

    # Staff must sign in with an authenticator app as well as a password. Someone who
    # doesn't have it yet can sign in, but only to set it up. Off, it is their choice.
    require_staff_mfa: bool = False
    # How many proxies or load balancers stand between visitors and this API and
    # add to X-Forwarded-For. 0: that header is ignored, since anyone can send it.
    # Set this when there is one, or everybody seems to come from one address.
    trusted_proxies: int = 0

    @property
    def is_demo(self) -> bool:
        return self.environment != "production"

    @property
    def shows_codes(self) -> bool:
        """Sign-in codes on screen, instead of a real SMS."""
        return self.sms_provider == "console" and self.is_demo

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
