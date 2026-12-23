"""Settings that are fine for trying the app out, but not with real patients.

With ENVIRONMENT=production the API refuses to start until they are right, so a
forgotten setting is noticed on the first day and not after a break-in.
"""

import logging

from sqlalchemy.engine import make_url

from .config import Settings, get_settings

log = logging.getLogger(__name__)


class UnsafeSettings(RuntimeError):
    pass


def problems(s: Settings) -> list[str]:
    """What must change before this can run with real patients. Never repeats a secret."""
    out = []
    # The secrets in the code, .env.example and docker-compose.yml all say "change-me".
    if "change-me" in s.jwt_secret or len(s.jwt_secret) < 32:
        out.append("JWT_SECRET must be a long random secret of your own (32 characters or more). "
                   'Make one with: python -c "import secrets; print(secrets.token_urlsafe(48))"')
    if s.cors_allow_lan:
        out.append("CORS_ALLOW_LAN must be false. List your website's address in CORS_ORIGINS instead.")
    if make_url(s.database_url).get_backend_name() == "sqlite":
        out.append("DATABASE_URL must point to a PostgreSQL database. SQLite is only for trying the app out.")
    if not s.require_staff_mfa:
        out.append("REQUIRE_STAFF_MFA must be true, so staff sign in with an authenticator app as well.")
    return out


def check(s: Settings | None = None) -> None:
    s = s or get_settings()
    if s.environment != "production":
        return
    found = problems(s)
    if found:
        lines = ["These settings are not safe with ENVIRONMENT=production:", *found]
        raise UnsafeSettings("\n- ".join(lines))
    if s.sms_provider == "console":
        log.warning("SMS_PROVIDER is console, so no SMS is sent. "
                    "Patients without the app can't get a sign-in code.")
