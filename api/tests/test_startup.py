"""With real patients, the API won't start with settings meant for trying it out."""

import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from app import seed, startup
from app.config import Settings, get_settings
from app.main import app
from app.routers import portal

GOOD = {
    "environment": "production", "database_url": "postgresql+psycopg://u:p@db/mediflow",
    "jwt_secret": "p8Zq3vN6xK1sT9wB4yF7cJ2mH5gR0dLa", "cors_allow_lan": False, "require_staff_mfa": True,
}


def settings(**changes):
    return Settings(_env_file=None, **{**GOOD, **changes})


def test_good_settings_start():
    startup.check(settings())


def test_the_demo_starts_as_it_is():
    startup.check(Settings(_env_file=None))


@pytest.mark.parametrize(("change", "names"), [
    ({"jwt_secret": Settings.model_fields["jwt_secret"].default}, "JWT_SECRET"),
    ({"jwt_secret": "change-me-to-a-long-random-string-of-at-least-32-chars"}, "JWT_SECRET"),
    ({"jwt_secret": "short"}, "JWT_SECRET"),
    ({"cors_allow_lan": True}, "CORS_ALLOW_LAN"),
    ({"database_url": "sqlite:///./mediflow-dev.db"}, "DATABASE_URL"),
    ({"require_staff_mfa": False}, "REQUIRE_STAFF_MFA"),
])
def test_each_unsafe_setting_stops_it(change, names):
    with pytest.raises(startup.UnsafeSettings) as e:
        startup.check(settings(**change))
    assert names in str(e.value) and str(e.value).count("\n- ") == 1
    for v in change.values():
        if isinstance(v, str) and "jwt_secret" in change:
            assert v not in str(e.value)


def test_a_misspelt_environment_is_an_error():
    with pytest.raises(ValueError):
        settings(environment="prod")


def test_the_real_server_refuses():
    r = subprocess.run([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8198"],
                       capture_output=True, text=True, timeout=60,
                       env={"ENVIRONMENT": "production", "RUN_JOBS": "false"})
    assert r.returncode != 0
    for name in ("JWT_SECRET", "CORS_ALLOW_LAN", "DATABASE_URL", "REQUIRE_STAFF_MFA"):
        assert name in r.stderr


def test_codes_are_never_on_screen_in_production(client, practice, monkeypatch, capsys):
    monkeypatch.setattr(portal, "generate_code", lambda: "918273")
    client.post("/portal/register", params={"practice_id": practice.id}, json={
        "first_name": "A", "last_name": "B", "date_of_birth": "1990-01-01", "mobile_number": "0820000001",
        "popia_consent": True})
    who = {"practice_id": practice.id, "mobile_number": "0820000001"}
    for path in ("/portal/login/request-code", "/portal/signup/request-code"):
        assert client.post(path, json=who).json()["dev_code"] == "918273"  # the demo
    assert "918273" in capsys.readouterr().out
    monkeypatch.setattr(get_settings(), "environment", "production")
    for path in ("/portal/login/request-code", "/portal/signup/request-code"):
        r = client.post(path, json=who)
        assert r.status_code == 202 and "918273" not in r.text
    assert "918273" not in capsys.readouterr().out  # nor in the server's log


def test_demo_people_are_never_added_in_production(monkeypatch):
    monkeypatch.setattr(get_settings(), "environment", "production")
    with pytest.raises(SystemExit):
        seed.run(reset=True)


def test_it_checks_when_the_app_starts(monkeypatch):
    monkeypatch.setattr(get_settings(), "environment", "production")
    with pytest.raises(startup.UnsafeSettings), TestClient(app):
        pass
