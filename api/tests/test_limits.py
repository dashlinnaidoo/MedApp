"""Guessing passwords, codes and check-in details is slowed down, without locking honest people out."""

import threading
from datetime import date, datetime, timedelta, timezone

import pyotp
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from starlette.requests import Request

from app import jobs, limits
from app.config import get_settings
from app.main import app
from app.models import Attempt, OutboundMessage, Patient, Role

from .conftest import make_staff
from .test_jobs import own_db  # noqa: F401  (a fixture)

START = datetime(2026, 5, 4, 10, 0, tzinfo=timezone.utc)
PW = "pw-123456"


@pytest.fixture()
def clock(monkeypatch):
    class Clock:
        now = START

        def forward(self, **by):
            self.now += timedelta(**by)

    c = Clock()
    monkeypatch.setattr(limits, "clock", lambda: c.now)
    return c


@pytest.fixture()
def staff(db_session, practice):
    return make_staff(db_session, practice, "rec@a.test")


def sign_in(client, password=PW, email="rec@a.test", **extra):
    return client.post("/auth/login", json={"email": email, "password": password, **extra})


def elsewhere(host="203.0.113.9"):
    """Someone at another internet address."""
    return TestClient(app, client=(host, 1234))


# --- staff ------------------------------------------------------------------------


def test_five_wrong_passwords_then_a_wait(client, staff, clock):
    for _ in range(5):
        assert sign_in(client, "nope").status_code == 401
    clock.forward(minutes=5)
    r = sign_in(client)  # even the right password waits now
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "600"
    assert r.json()["detail"] == "Too many wrong tries. Please wait 10 minutes and try again."
    clock.forward(minutes=10)
    assert sign_in(client).status_code == 200


def test_trying_while_locked_does_not_make_the_wait_longer(client, staff, clock):
    for _ in range(5):
        sign_in(client, "nope")
    for _ in range(14):
        clock.forward(minutes=1)
        assert sign_in(client, "nope").status_code == 429
    clock.forward(minutes=1)
    assert sign_in(client).status_code == 200


def test_signing_in_clears_the_count(client, staff, clock):
    for _ in range(3):
        for _ in range(4):
            assert sign_in(client, "nope").status_code == 401
        assert sign_in(client).status_code == 200


def test_the_email_is_the_same_in_capitals(client, staff, clock):
    for email in ("rec@a.test", "REC@a.test", " Rec@A.test ", "rec@a.test", "reC@a.test"):
        assert sign_in(client, "nope", email).status_code == 401
    assert sign_in(client).status_code == 429


def test_an_unknown_email_gets_exactly_the_same_answers(client, staff, clock):
    known = [sign_in(client, "nope") for _ in range(6)]
    unknown = [sign_in(client, "nope", "nobody@a.test") for _ in range(6)]
    assert [(r.status_code, r.json()) for r in known] == [(r.status_code, r.json()) for r in unknown]


def test_one_colleague_does_not_lock_another(client, db_session, practice, staff, clock):
    make_staff(db_session, practice, "doc@a.test", Role.doctor)
    for _ in range(6):
        sign_in(client, "nope")
    assert sign_in(client, email="doc@a.test").status_code == 200


def test_fifty_wrong_from_one_address(client, staff, clock, monkeypatch):
    monkeypatch.setattr("app.routers.auth.NO_ONES_PASSWORD", staff.password_hash)  # a quick one to check
    for i in range(50):
        assert sign_in(client, "nope", f"guess{i}@a.test").status_code == 401
    assert sign_in(client).status_code == 429
    assert sign_in(elsewhere()).status_code == 200
    clock.forward(minutes=15)
    assert sign_in(client).status_code == 200


def test_many_good_sign_ins_from_one_address_are_fine(client, staff, clock):
    for _ in range(60):
        assert sign_in(client).status_code == 200


def test_an_outsider_cannot_lock_the_practice_out(client, staff, clock):
    assert sign_in(client).status_code == 200  # the front desk computer
    for _ in range(6):
        last = sign_in(elsewhere(), "nope")
    assert last.status_code == 429
    assert sign_in(client).status_code == 200
    # Reception signing in doesn't give the outsider more tries.
    assert sign_in(elsewhere(), "nope").status_code == 429
    # The front desk has its own five tries.
    for _ in range(5):
        assert sign_in(client, "nope").status_code == 401
    assert sign_in(client).status_code == 429


def test_wrong_authenticator_codes_count_but_a_missing_one_does_not(client, db_session, staff, clock):
    staff.mfa_secret = pyotp.random_base32()
    db_session.commit()
    for _ in range(8):
        r = sign_in(client)
        assert r.status_code == 401 and "MFA" in r.json()["detail"]
    for _ in range(5):
        assert sign_in(client, mfa_code="abcdef").status_code == 401
        sign_in(client)  # knowing the password doesn't clear the count
    assert sign_in(client, mfa_code=pyotp.TOTP(staff.mfa_secret).now()).status_code == 429


# --- patients ---------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/portal/login/request-code", "/portal/signup/request-code"])
def test_three_codes_in_a_quarter_and_ten_a_day(client, db_session, practice, clock, path):
    db_session.add(Patient(practice_id=practice.id, first_name="A", last_name="B",
                           date_of_birth=date(1990, 1, 1), mobile_number="+27820000001"))
    db_session.commit()

    def ask(number="082 000 0001"):
        return client.post(path, json={"practice_id": practice.id, "mobile_number": number})

    for number in ("082 000 0001", "+27820000001", "0820000001"):
        assert ask(number).status_code == 202
    r = ask()
    assert r.status_code == 429 and r.headers["Retry-After"] == "900"
    assert "newest code" in r.json()["detail"] and "15 minutes" in r.json()["detail"]
    assert db_session.scalar(select(func.count()).select_from(OutboundMessage)) == 3
    assert ask("0820000002").status_code == 202  # another number is unaffected
    for n in (3, 3, 1):
        clock.forward(minutes=15)
        for _ in range(n):
            assert ask().status_code == 202
    clock.forward(minutes=15)
    r = ask()
    assert r.status_code == 429 and "about 23 hours" in r.json()["detail"]
    clock.forward(hours=23, minutes=15)
    assert ask().status_code == 202


def test_asking_for_codes_does_not_show_who_is_a_patient(client, db_session, practice, clock, monkeypatch):
    monkeypatch.setattr(get_settings(), "sms_provider", "real")
    db_session.add(Patient(practice_id=practice.id, first_name="A", last_name="B",
                           date_of_birth=date(1990, 1, 1), mobile_number="+27820000001"))
    db_session.commit()

    def answers(number):
        rs = [client.post("/portal/login/request-code",
                          json={"practice_id": practice.id, "mobile_number": number}) for _ in range(4)]
        rs += [client.post("/portal/login/verify", json={"practice_id": practice.id, "mobile_number": number,
                                                         "code": "x"}) for _ in range(20)]
        return [(r.status_code, r.json()) for r in rs]

    assert answers("0820000001") == answers("0820000009")


@pytest.mark.parametrize("path", ["/portal/login", "/portal/signup"])
def test_guessing_codes_stops_even_with_new_codes(client, db_session, practice, clock, monkeypatch, path):
    monkeypatch.setattr("app.routers.portal.generate_code", lambda: "123456")
    db_session.add(Patient(practice_id=practice.id, first_name="A", last_name="B",
                           date_of_birth=date(1990, 1, 1), mobile_number="+27820000001"))
    db_session.commit()
    who = {"practice_id": practice.id, "mobile_number": "0820000001"}
    ask = "/request-code"
    for _ in range(3):
        assert client.post(path + ask, json=who).status_code == 202
        for _ in range(5):
            assert client.post(path + "/verify", json={**who, "code": "000000"}).status_code == 401
    assert client.post(path + "/verify", json={**who, "code": "123456"}).status_code == 429
    clock.forward(minutes=15)
    assert client.post(path + ask, json=who).status_code == 202
    assert client.post(path + "/verify", json={**who, "code": "123456"}).status_code == 200


# --- kiosk and links --------------------------------------------------------------


def test_ten_wrong_check_ins_from_one_device(client, db_session, practice, reception, clock):
    pid = client.post("/patients", headers=reception, json={
        "first_name": "J", "last_name": "S", "date_of_birth": "1948-09-02", "id_number": "4809020000000",
    }).json()["patient"]["id"]

    def book():
        return client.post("/appointments", headers=reception, json={
            "patient_id": pid, "starts_at": datetime.now(timezone.utc).isoformat()}).json()["reference"]

    def arrive(who, ref):
        return who.post("/checkin", json={"practice_id": practice.id, "reference": ref})

    for i in range(9):
        assert arrive(client, f"WRONG{i}").status_code == 404
    assert client.post("/checkin", json={"practice_id": practice.id}).status_code == 422  # not a guess
    ref = book()
    assert arrive(client, ref).status_code == 200
    assert arrive(client, "WRONG9").status_code == 404  # arriving didn't clear the count
    r = arrive(client, "WRONG0")
    assert r.status_code == 429 and "reception" in r.json()["detail"] and r.headers["Retry-After"] == "300"
    assert arrive(elsewhere(), "WRONG0").status_code == 404
    clock.forward(minutes=5)
    assert arrive(client, "WRONG0").status_code == 404


def test_links_have_a_loose_limit_for_each_address(client, practice, clock):
    def guess(who):
        return who.post("/prepare/not-a-link/open", json={"date_of_birth": "1990-01-01"})

    for _ in range(60):
        assert guess(client).status_code == 404
    assert guess(client).status_code == 429
    assert guess(elsewhere()).status_code == 404


# --- the counter itself -----------------------------------------------------------


def test_guesses_at_the_same_moment_are_all_counted(own_db):  # noqa: F811
    start, passed = threading.Barrier(12), []

    def guess():
        start.wait()
        with own_db() as db:
            try:
                limits.check(db, limits.Limit("k", 5, timedelta(minutes=15)))
                passed.append(1)
            except HTTPException as e:
                assert e.status_code == 429

    threads = [threading.Thread(target=guess) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(passed) <= 5
    with own_db() as db:  # refused tries left nothing behind
        assert db.scalar(select(func.count()).select_from(Attempt)) == len(passed)


def test_what_is_kept_does_not_name_anyone(client, db_session, staff, clock):
    sign_in(client, "nope", "x" * 5000 + "@a.test")
    sign_in(client, "nope")
    keys = list(db_session.scalars(select(Attempt.key)))
    assert keys and all(len(k) <= 200 and "@" not in k for k in keys)


def test_old_attempts_are_tidied(client, db_session, staff, clock):
    sign_in(client)
    sign_in(client, "nope")
    assert limits.tidy_attempts(db_session, START + timedelta(hours=23)) == 0
    assert limits.tidy_attempts(db_session, START + timedelta(hours=25)) == 2
    # The address they work from is remembered for longer.
    assert db_session.scalar(select(func.count()).select_from(Attempt)) == 1
    assert limits.tidy_attempts(db_session, START + timedelta(days=31)) == 1
    assert jobs.JOBS["tidy_attempts"].every == timedelta(days=1)


@pytest.mark.parametrize(("proxies", "forwarded", "expected"), [
    (0, "198.51.100.7", "10.0.0.5"),  # not configured: anyone can write this header
    (1, "198.51.100.7", "198.51.100.7"),
    (1, "1.1.1.1, 198.51.100.7", "198.51.100.7"),  # the first part came from the visitor
    (2, "1.1.1.1, 198.51.100.7, 10.0.0.9", "198.51.100.7"),
    (2, "198.51.100.7", "10.0.0.5"),  # didn't come through both proxies
    (1, "198.51.100.7:4711", "198.51.100.7"),
    (1, "nonsense", "10.0.0.5"),
    (1, None, "10.0.0.5"),
    (1, "2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),  # one household has a whole range
    (1, "[2001:db8:1:2:aaaa::1]:4711", "2001:db8:1:2::/64"),
    (1, "::ffff:198.51.100.7", "198.51.100.7"),
])
def test_which_address_counts(monkeypatch, proxies, forwarded, expected):
    monkeypatch.setattr(get_settings(), "trusted_proxies", proxies)
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    request = Request({"type": "http", "client": ("10.0.0.5", 1), "headers": headers})
    assert limits.address(request) == expected


def test_very_long_passwords_and_codes_are_just_wrong(client, practice, staff, clock):
    assert sign_in(client, "x" * 500).status_code == 401
    r = client.post("/portal/login/verify", json={"practice_id": practice.id, "mobile_number": "0820000001",
                                                  "code": "1" * 500})
    assert r.status_code == 422


def test_registering_without_a_code_has_a_loose_limit(client, practice, clock):
    def register(who):
        return who.post("/portal/register", params={"practice_id": practice.id}, json={
            "first_name": "A", "last_name": "B", "date_of_birth": "1990-01-01"})

    for _ in range(60):
        assert register(client).status_code == 422
    assert register(client).status_code == 429
    assert register(elsewhere()).status_code == 422
