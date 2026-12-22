"""Visit types, urgent times, and patients confirming and moving their own bookings."""

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.models import (
    PractitionerSchedule,
    Role,
    StaffUser,
    UrgentSlot,
    VisitType,
)
from app.scheduling import open_slots

from .conftest import login, make_practice, make_staff, patient_token
from .test_clinical_billing import setup_team

TZ = ZoneInfo("Africa/Johannesburg")
DAY = datetime.now(TZ).date() + timedelta(days=9)


def at(hh, mm=0, day=DAY):
    return datetime.combine(day, time(hh, mm), tzinfo=TZ).astimezone(timezone.utc)


def clock(slots):
    return [datetime.fromisoformat(s).astimezone(TZ).strftime("%H:%M") for s in slots]


def morning(db, practice, email="doc@a.test", start=time(8), end=time(9), minutes=15):
    """A doctor who works 08:00 to 09:00 every day."""
    doc = db.query(StaffUser).filter_by(email=email).one()
    for wd in range(7):
        db.add(
            PractitionerSchedule(
                practice_id=practice.id,
                practitioner_id=doc.id,
                weekday=wd,
                start_time=start,
                end_time=end,
                slot_minutes=minutes,
            )
        )
    db.commit()
    return doc


@pytest.fixture()
def team(client, db_session, practice, monkeypatch):
    h = setup_team(client, db_session, practice)
    doc = morning(db_session, practice)
    db_session.add(VisitType(practice_id=practice.id, name="Procedure", minutes=30, order=2))
    db_session.commit()
    me, h["sarah"] = patient_token(client, practice, monkeypatch)
    h["doc_id"], h["sarah_id"], h["practice_id"] = doc.id, me["id"], practice.id
    return h


def free(client, h, who="sarah", day=DAY, **params):
    base = "/portal/availability" if who == "sarah" else "/availability"
    r = client.get(
        base, params={"practitioner_id": h["doc_id"], "day": day.isoformat(), **params}, headers=h[who]
    )
    assert r.status_code == 200, r.text
    return clock(r.json())


def book(client, h, starts, type_="General consultation", **extra):
    return client.post(
        "/portal/appointments",
        headers=h["sarah"],
        json={
            "starts_at": starts.isoformat(),
            "practitioner_id": h["doc_id"],
            "consultation_type": type_,
            **extra,
        },
    )


# --- visit types -------------------------------------------------------------


def test_a_30_minute_visit_needs_two_free_quarters_and_ends_before_closing(client, db_session, team):
    assert free(client, team) == ["08:00", "08:15", "08:30", "08:45"]
    assert free(client, team, visit_type="Procedure") == ["08:00", "08:15", "08:30"]
    assert book(client, team, at(8, 30)).json()["duration_minutes"] == 15
    assert free(client, team, visit_type="Procedure") == ["08:00"]
    r = book(client, team, at(8, 15), "Procedure")
    assert r.status_code == 409 and "no longer available" in r.json()["detail"]
    r = book(client, team, at(8, 0), "Procedure")
    assert r.status_code == 201 and r.json()["duration_minutes"] == 30
    assert free(client, team) == ["08:45"]


def test_an_unknown_kind_of_visit_keeps_the_doctors_own_length(client, team):
    assert free(client, team, visit_type="Something else") == ["08:00", "08:15", "08:30", "08:45"]
    assert book(client, team, at(8), "Something else").json()["duration_minutes"] == 15


def test_reception_gets_the_length_of_the_visit_too(client, team):
    r = client.post(
        "/appointments",
        headers=team["desk"],
        json={
            "patient_id": team["sarah_id"],
            "starts_at": at(8).isoformat(),
            "practitioner_id": team["doc_id"],
            "consultation_type": "Procedure",
        },
    )
    assert r.json()["duration_minutes"] == 30


def test_the_manager_looks_after_visit_types(client, db_session, team):
    new = {"name": " Pap smear ", "minutes": 20, "online": False, "tariff_code": "0190"}
    assert client.post("/visit-types", json=new, headers=team["desk"]).status_code == 403
    r = client.post("/visit-types", json=new, headers=team["mgr"])
    assert r.status_code == 201 and r.json()["name"] == "Pap smear"
    vid = r.json()["id"]
    r = client.post("/visit-types", json=new, headers=team["mgr"])
    assert r.status_code == 409 and "already" in r.json()["detail"]
    r = client.post("/visit-types", json={**new, "name": "X", "tariff_code": "9999"}, headers=team["mgr"])
    assert r.status_code == 422 and "price list" in r.json()["detail"]
    assert [t["name"] for t in client.get("/visit-types", headers=team["desk"]).json()] == [
        "Pap smear",
        "Procedure",
    ]
    # Patients only see the online ones, and can't book the others.
    assert [t["name"] for t in client.get("/portal/visit-types", headers=team["sarah"]).json()] == [
        "Procedure"
    ]
    assert book(client, team, at(8), "Pap smear").status_code == 409
    client.patch(f"/visit-types/{vid}", json={"online": True, "minutes": 45}, headers=team["mgr"])
    assert {
        t["name"]: t["minutes"] for t in client.get("/portal/visit-types", headers=team["sarah"]).json()
    } == {"Pap smear": 45, "Procedure": 30}
    client.patch(f"/visit-types/{vid}", json={"active": False}, headers=team["mgr"])
    assert len(client.get("/portal/visit-types", headers=team["sarah"]).json()) == 1
    assert client.delete(f"/visit-types/{vid}", headers=team["mgr"]).status_code == 204
    # Another practice's are out of reach.
    other = make_practice(db_session, "B")
    theirs = VisitType(practice_id=other.id, name="Theirs")
    db_session.add(theirs)
    db_session.commit()
    assert (
        client.patch(f"/visit-types/{theirs.id}", json={"minutes": 5}, headers=team["mgr"]).status_code == 404
    )
    assert client.delete(f"/visit-types/{theirs.id}", headers=team["mgr"]).status_code == 404


# --- urgent times ------------------------------------------------------------


def urgent(client, h, who="desk", start="08:15:00", minutes=15, staff=None):
    return client.put(
        f"/staff/{staff or h['doc_id']}/urgent-slots",
        headers=h[who],
        json=[{"weekday": DAY.weekday(), "start_time": start, "minutes": minutes}],
    )


def test_urgent_times_are_hidden_from_patients_and_marked_for_staff(client, team):
    before = book(client, team, at(8, 45)).json()
    assert urgent(client, team).status_code == 200
    assert free(client, team) == ["08:00", "08:30"]
    # Nor can a longer visit run into one.
    assert free(client, team, visit_type="Procedure") == []
    r = book(client, team, at(8, 15))
    assert r.status_code == 409
    assert free(client, team, "desk") == ["08:00", "08:30"]
    r = client.get(
        "/availability/urgent",
        params={"practitioner_id": team["doc_id"], "day": DAY.isoformat()},
        headers=team["desk"],
    )
    assert clock(r.json()) == ["08:15"]
    r = client.post(
        "/appointments",
        headers=team["desk"],
        json={
            "patient_id": team["sarah_id"],
            "starts_at": at(8, 15).isoformat(),
            "practitioner_id": team["doc_id"],
        },
    )
    assert r.status_code == 201
    # Bookings made earlier stay as they are.
    mine = client.get("/portal/appointments", headers=team["sarah"]).json()
    assert before["id"] in [a["id"] for a in mine]


def test_open_slots_can_include_urgent_times(client, db_session, team):
    urgent(client, team)
    args = (db_session, team["practice_id"], team["doc_id"], DAY)
    assert at(8, 15) not in open_slots(*args)
    assert at(8, 15) in open_slots(*args, include_urgent=True)
    assert open_slots(*args, minutes=60) == []
    assert open_slots(*args, minutes=60, include_urgent=True) == [at(8)]


def test_who_may_change_urgent_times(client, db_session, practice, team):
    assert urgent(client, team, "doc").status_code == 200
    assert urgent(client, team, "mgr").status_code == 200
    assert urgent(client, team, "nurse").status_code == 403
    make_staff(db_session, practice, "doc2@a.test", Role.doctor)
    assert urgent(client, {**team, "doc2": login(client, "doc2@a.test")}, "doc2").status_code == 403
    r = client.put(
        f"/staff/{team['doc_id']}/urgent-slots",
        headers=team["desk"],
        json=[
            {"weekday": 1, "start_time": "08:00", "minutes": 30},
            {"weekday": 1, "start_time": "08:15", "minutes": 15},
        ],
    )
    assert r.status_code == 422 and "overlap" in r.json()["detail"]
    assert len(client.get(f"/staff/{team['doc_id']}/urgent-slots", headers=team["desk"]).json()) == 1
    theirs = make_staff(db_session, make_practice(db_session, "B"), "doc@b.test")
    assert urgent(client, team, staff=theirs.id).status_code == 404
    assert db_session.query(UrgentSlot).count() == 1
