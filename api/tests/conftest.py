import os

# Set before the app loads its settings: no real push messages and no job thread.
os.environ["PUSH_PROVIDER"] = "console"
os.environ["RUN_JOBS"] = "false"

import bcrypt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import Practice, Role, StaffUser
from app.security import hash_password

# Tests run on in-memory SQLite by default. Set TEST_DATABASE_URL to a
# throwaway PostgreSQL database to run them against the real thing (CI does).
TEST_DB = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(scope="session", autouse=True)
def quick_password_hashes():
    """The real cost factor makes every test sign-in take a quarter of a second."""
    real = bcrypt.gensalt
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.security.bcrypt.gensalt", lambda rounds=4, prefix=b"2b": real(4, prefix))
        yield


@pytest.fixture(autouse=True)
def ordinary_days(request, monkeypatch):
    """Tests book "today" and "tomorrow", so treat every day as a normal one,
    or they would fail around Christmas. Tests about holidays opt out."""
    if "public_holidays" not in request.keywords:
        monkeypatch.setattr("app.scheduling.holiday_name", lambda day: None)


@pytest.fixture(autouse=True)
def always_daytime(request, monkeypatch):
    """The waiting list only makes offers during the day, and tests also run at night."""
    if "sending_hours" not in request.keywords:
        monkeypatch.setattr("app.waitlist.within", lambda *_: True)


@pytest.fixture()
def db_session():
    if TEST_DB:
        engine = create_engine(TEST_DB)
        Base.metadata.drop_all(engine)
    else:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture()
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def make_practice(db, name="Practice A"):
    p = Practice(name=name)
    db.add(p)
    db.flush()
    return p


def make_staff(db, practice, email, role=Role.receptionist):
    u = StaffUser(practice_id=practice.id, email=email, full_name=email, role=role,
                  password_hash=hash_password("pw-123456"))
    db.add(u)
    db.commit()
    return u


@pytest.fixture()
def practice(db_session):
    return make_practice(db_session)


@pytest.fixture()
def reception(client, db_session, practice):
    make_staff(db_session, practice, "rec@a.test")
    tok = client.post("/auth/login", json={"email": "rec@a.test", "password": "pw-123456"})
    return {"Authorization": f"Bearer {tok.json()['access_token']}"}


def login(client, email):
    tok = client.post("/auth/login", json={"email": email, "password": "pw-123456"})
    return {"Authorization": f"Bearer {tok.json()['access_token']}"}


def add_all_day_schedule(db, practice, doctor):
    from datetime import time

    from app.models import PractitionerSchedule
    for wd in range(7):
        db.add(PractitionerSchedule(practice_id=practice.id, practitioner_id=doctor.id, weekday=wd,
                                    start_time=time(0, 0), end_time=time(23, 45), slot_minutes=15))
    db.commit()


def patient_token(client, practice, monkeypatch, mobile="0820000001", **extra):
    from app.routers import portal
    monkeypatch.setattr(portal, "generate_code", lambda: "123456")
    body = {"first_name": "Sarah", "last_name": "Example", "date_of_birth": "1990-04-12",
            "mobile_number": mobile, "popia_consent": True, **extra}
    me = client.post("/portal/register", params={"practice_id": practice.id}, json=body).json()
    client.post("/portal/login/request-code", json={"practice_id": practice.id, "mobile_number": mobile})
    tok = client.post("/portal/login/verify", json={"practice_id": practice.id, "mobile_number": mobile,
                                                    "code": "123456"}).json()["access_token"]
    return me, {"Authorization": f"Bearer {tok}"}
