import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import Practice, Role, StaffUser
from app.security import hash_password


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    yield session
    session.close()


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
