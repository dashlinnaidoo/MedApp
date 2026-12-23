"""Two-step sign-in: set up with a first right code, required if the practice says so, reset by a manager."""

import pyotp
import pytest
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from app import reset_mfa
from app.config import get_settings
from app.models import AuditLog, Role, StaffUser

from .conftest import login, make_practice, make_staff
from .test_limits import clock  # noqa: F401  (a fixture)

PW = "pw-123456"


@pytest.fixture()
def required(monkeypatch):
    monkeypatch.setattr(get_settings(), "require_staff_mfa", True)


@pytest.fixture()
def doctor(db_session, practice):
    return make_staff(db_session, practice, "doc@a.test", Role.doctor)


def sign_in(client, email="doc@a.test", code=None):
    return client.post("/auth/login", json={"email": email, "password": PW, "mfa_code": code})


def set_up(client, h):
    secret = client.post("/auth/mfa/setup", headers=h).json()["secret"]
    r = client.post("/auth/mfa/confirm", headers=h, json={"code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200, r.text
    return secret, {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_the_demo_needs_no_second_step(client, doctor):
    h = login(client, "doc@a.test")
    me = client.get("/auth/me", headers=h).json()
    assert me["must_set_up_mfa"] is False and me["mfa_enabled"] is False
    assert client.get("/appointments", headers=h).status_code == 200


def test_required_and_not_set_up_yet(client, doctor, required):
    r = sign_in(client)
    assert r.status_code == 200  # not locked out
    token = r.json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}
    assert client.get("/auth/me", headers=h).json()["must_set_up_mfa"] is True
    for path in ("/appointments", "/tasks/summary", "/practice", "/practitioners"):
        r = client.get(path, headers=h)
        assert r.status_code == 403 and "two-step sign-in" in r.json()["detail"]
    device = {"push_token": "t", "platform": "ios"}
    assert client.post("/staff-devices", headers=h, json=device).status_code == 403
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect(f"/ws/queue?token={token}") as ws:
            ws.receive_text()
    assert closed.value.code == 4403

    secret, full = set_up(client, h)
    assert client.get("/appointments", headers=full).status_code == 200
    assert client.get("/auth/me", headers=full).json()["must_set_up_mfa"] is False
    # The token from before the set-up stays limited.
    assert client.get("/appointments", headers=h).status_code == 403
    assert sign_in(client).status_code == 401
    assert sign_in(client, code=pyotp.TOTP(secret).now()).status_code == 200


def test_switching_it_on_stops_sessions_without_it(client, doctor, monkeypatch):
    h = login(client, "doc@a.test")
    monkeypatch.setattr(get_settings(), "require_staff_mfa", True)
    assert client.get("/appointments", headers=h).status_code == 403
    assert client.get("/auth/me", headers=h).json()["must_set_up_mfa"] is True


def test_it_only_starts_after_a_right_code(client, db_session, doctor):
    h = login(client, "doc@a.test")
    r = client.post("/auth/mfa/setup", headers=h).json()
    assert r["otpauth_uri"].startswith("otpauth://totp/")
    # Pressing the button twice gives the same key, so the one on screen always works.
    assert client.post("/auth/mfa/setup", headers=h).json() == r
    assert client.post("/auth/mfa/confirm", headers=h, json={"code": "abcdef"}).status_code == 422
    assert sign_in(client).status_code == 200
    assert client.get("/auth/me", headers=h).json()["mfa_enabled"] is False

    code = pyotp.TOTP(r["secret"]).now()
    spaced = f"{code[:3]} {code[3:]}"
    assert client.post("/auth/mfa/confirm", headers=h, json={"code": spaced}).status_code == 200
    assert client.post("/auth/mfa/confirm", headers=h, json={"code": code}).status_code == 200  # tapped twice
    assert sign_in(client).status_code == 401
    assert sign_in(client, code=spaced).status_code == 200
    rows = db_session.scalars(select(AuditLog).where(AuditLog.action == "mfa_on")).all()
    assert [a.entity_id for a in rows] == [doctor.id]


def test_confirming_before_starting(client, doctor):
    h = login(client, "doc@a.test")
    assert client.post("/auth/mfa/confirm", headers=h, json={"code": "123456"}).status_code == 409


def test_guessing_the_first_code_is_limited(client, doctor, clock):  # noqa: F811
    h = login(client, "doc@a.test")
    client.post("/auth/mfa/setup", headers=h)
    for _ in range(5):
        assert client.post("/auth/mfa/confirm", headers=h, json={"code": "abcdef"}).status_code == 422
    assert client.post("/auth/mfa/confirm", headers=h, json={"code": "abcdef"}).status_code == 429


def test_moving_to_a_new_phone_needs_a_code_from_the_old_one(client, doctor, clock):  # noqa: F811
    old, h = set_up(client, login(client, "doc@a.test"))
    assert client.post("/auth/mfa/setup", headers=h).status_code == 422
    assert client.post("/auth/mfa/setup", headers=h, json={"code": "abcdef"}).status_code == 422
    r = client.post("/auth/mfa/setup", headers=h, json={"code": pyotp.TOTP(old).now()})
    assert r.status_code == 200 and r.json()["secret"] != old
    # Until the new phone's first code, the old one keeps working.
    assert sign_in(client, code=pyotp.TOTP(old).now()).status_code == 200
    new = r.json()["secret"]
    r = client.post("/auth/mfa/confirm", headers=h, json={"code": pyotp.TOTP(new).now()})
    assert r.status_code == 200
    assert sign_in(client, code=pyotp.TOTP(new).now()).status_code == 200
    assert sign_in(client, code=pyotp.TOTP(old).now()).status_code == 401


def test_a_manager_resets_a_colleague(client, db_session, practice, doctor):
    make_staff(db_session, practice, "man@a.test", Role.practice_manager)
    boss = login(client, "man@a.test")
    secret, h = set_up(client, login(client, "doc@a.test"))
    assert client.post(f"/staff/{doctor.id}/mfa/reset", headers=h).status_code == 403  # not a manager
    r = client.post(f"/staff/{doctor.id}/mfa/reset", headers=boss)
    assert r.status_code == 200 and r.json()["mfa_enabled"] is False
    assert sign_in(client).status_code == 200
    log = db_session.scalars(select(AuditLog).where(AuditLog.action == "mfa_reset")).one()
    assert log.entity_id == doctor.id and secret not in str(log.detail)


def test_who_a_manager_cannot_reset(client, db_session, practice, doctor):
    boss = make_staff(db_session, practice, "man@a.test", Role.practice_manager)
    admin = make_staff(db_session, practice, "sys@a.test", Role.system_admin)
    other = make_staff(db_session, make_practice(db_session, "B"), "doc@b.test", Role.doctor)
    h = login(client, "man@a.test")
    assert client.post(f"/staff/{boss.id}/mfa/reset", headers=h).status_code == 409
    assert client.post(f"/staff/{admin.id}/mfa/reset", headers=h).status_code == 403
    assert client.post(f"/staff/{other.id}/mfa/reset", headers=h).status_code == 404


def test_after_a_reset_the_colleague_sets_it_up_again(client, db_session, practice, doctor, required):
    make_staff(db_session, practice, "man@a.test", Role.practice_manager)
    _, boss = set_up(client, login(client, "man@a.test"))
    _, h = set_up(client, login(client, "doc@a.test"))
    client.post(f"/staff/{doctor.id}/mfa/reset", headers=boss)
    assert client.get("/appointments", headers=h).status_code == 403  # their open session too
    assert sign_in(client).status_code == 200


def test_the_only_manager_lost_their_phone(client, db_session, practice, capsys, monkeypatch):
    boss = make_staff(db_session, practice, "man@a.test", Role.practice_manager)
    set_up(client, login(client, "man@a.test"))
    monkeypatch.setattr(reset_mfa, "SessionLocal", lambda: db_session)
    assert reset_mfa.main("nobody@a.test") == 1
    assert reset_mfa.main("MAN@a.test") == 0
    assert db_session.get(StaffUser, boss.id).mfa_secret is None
    assert sign_in(client, "man@a.test").status_code == 200
    log = db_session.scalars(select(AuditLog).where(AuditLog.action == "mfa_reset")).one()
    assert log.actor == "command_line"
