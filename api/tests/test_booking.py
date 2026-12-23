"""Visit types, urgent times, and patients confirming and moving their own bookings."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.jobs import send_reminders
from app.models import (
    Appointment,
    AuditLog,
    OutboundMessage,
    Patient,
    PractitionerSchedule,
    Role,
    StaffUser,
    Task,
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


# --- confirming and moving ----------------------------------------------------


@pytest.fixture()
def told(monkeypatch):
    """Every live update sent to the practice's screens."""
    seen = []
    monkeypatch.setattr("app.realtime.hub.notify", lambda practice_id, event: seen.append(event["type"]))
    return seen


def confirm(client, h, appt):
    return client.post(f"/portal/appointments/{appt['id']}/confirm", headers=h["sarah"])


def move(client, h, appt, starts, who="sarah", **extra):
    return client.post(
        f"/portal/appointments/{appt['id']}/move",
        headers=h[who],
        json={"starts_at": starts.isoformat(), **extra},
    )


def audits(db, appt, action):
    return db.query(AuditLog).filter_by(entity_id=appt["id"], action=action).all()


def test_confirming_twice_is_the_same_as_once(client, db_session, team, told):
    appt = book(client, team, at(8)).json()
    told.clear()
    first, second = confirm(client, team, appt), confirm(client, team, appt)
    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json()["status"] == second.json()["status"] == "confirmed"
    assert len(audits(db_session, appt, "confirm")) == 1 and told.count("appointment.changed") == 1
    assert db_session.get(Appointment, appt["id"]).confirmed_at is not None
    client.post(f"/portal/appointments/{appt['id']}/cancel", headers=team["sarah"])
    assert confirm(client, team, appt).status_code == 409


def test_screens_hear_about_everything_a_patient_does(client, team, told):
    appt = book(client, team, at(8)).json()
    assert told == ["appointment.created"]
    move(client, team, appt, at(8, 15))
    client.post(f"/portal/appointments/{appt['id']}/cancel", headers=team["sarah"])
    assert told.count("appointment.changed") == 2


def test_moving_keeps_the_booking_and_starts_its_reminders_again(client, db_session, team):
    appt = book(client, team, at(8)).json()
    confirm(client, team, appt)
    row = db_session.get(Appointment, appt["id"])
    row.reminder_week_sent_at = row.reminder_sent_at = datetime.now(timezone.utc)
    db_session.add(
        Task(
            practice_id=team["practice_id"],
            kind="move_booking",
            title="Move",
            appointment_id=row.id,
            assigned_role="receptionist",
            dedupe_key=f"move_booking:{row.id}",
        )
    )
    db_session.commit()
    r = move(client, team, appt, at(8, 30))
    assert r.status_code == 200, r.text
    new = r.json()
    assert (new["id"], new["reference"], new["status"]) == (appt["id"], appt["reference"], "booked")
    row = db_session.get(Appointment, appt["id"])
    assert row.starts_at == at(8, 30)
    assert (row.reminder_week_sent_at, row.reminder_sent_at, row.confirmed_at) == (None, None, None)
    assert free(client, team) == ["08:00", "08:15", "08:45"]
    (a,) = audits(db_session, appt, "move")
    assert (a.detail["from"], a.detail["to"]) == (at(8).isoformat(), at(8, 30).isoformat())
    assert db_session.query(Task).one().status == "done"
    # A second tap changes nothing and sends nothing.
    sent = db_session.query(OutboundMessage).count()
    assert move(client, team, appt, at(8, 30)).status_code == 200
    assert db_session.query(OutboundMessage).count() == sent and len(audits(db_session, appt, "move")) == 1
    history = client.get(f"/appointments/{appt['id']}/activity", headers=team["desk"]).json()
    assert [(x["what"], x["who"]) for x in history if "tim" in x["what"] or "onfirm" in x["what"]] == [
        ("Confirmed", "Patient"),
        ("Moved to another time", "Patient"),
    ]


def test_a_time_that_has_just_gone_leaves_the_old_booking_alone(client, db_session, team):
    appt = book(client, team, at(8)).json()
    other = client.post(
        "/patients",
        headers=team["desk"],
        json={"first_name": "Thabo", "last_name": "N", "date_of_birth": "1985-01-01"},
    ).json()["patient"]["id"]
    client.post(
        "/appointments",
        headers=team["desk"],
        json={"patient_id": other, "starts_at": at(8, 30).isoformat(), "practitioner_id": team["doc_id"]},
    )
    r = move(client, team, appt, at(8, 30))
    assert r.status_code == 409 and "still booked" in r.json()["detail"]
    row = db_session.get(Appointment, appt["id"])
    db_session.refresh(row)
    assert (row.starts_at, row.status.value) == (at(8), "booked")


def test_a_longer_visit_can_shift_by_one_slot(client, team):
    appt = book(client, team, at(8), "Procedure").json()
    assert free(client, team, visit_type="Procedure") == ["08:30"]
    assert free(client, team, moving=appt["id"]) == ["08:00", "08:15", "08:30"]
    r = move(client, team, appt, at(8, 15))
    assert r.status_code == 200 and r.json()["duration_minutes"] == 30


def test_moving_until_the_visit_starts_and_only_your_own(client, db_session, practice, team, monkeypatch):
    lily = Patient(
        practice_id=practice.id,
        first_name="Lily",
        last_name="E",
        date_of_birth=date(2018, 1, 1),
        guardian_patient_id=team["sarah_id"],
    )
    db_session.add(lily)
    db_session.commit()
    appt = book(client, team, at(8), for_patient_id=lily.id).json()
    assert move(client, team, appt, at(8, 15)).status_code == 200
    # Someone else's booking doesn't exist for you.
    _, thabo = patient_token(client, practice, monkeypatch, mobile="0820000002", first_name="Thabo")
    assert move(client, {"thabo": thabo}, appt, at(8, 30), "thabo").status_code == 404
    assert (
        client.get(
            "/portal/availability",
            headers=thabo,
            params={"practitioner_id": team["doc_id"], "day": DAY.isoformat(), "moving": appt["id"]},
        ).status_code
        == 404
    )
    # Two visits at one time aren't possible.
    mine = book(client, team, at(8, 45), for_patient_id=lily.id).json()
    assert move(client, team, mine, at(8, 15)).status_code == 409
    row = db_session.get(Appointment, appt["id"])
    row.starts_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    r = move(client, team, appt, at(8, 30))
    assert r.status_code == 409 and "phone the practice" in r.json()["detail"]


def test_moving_to_another_doctor(client, db_session, practice, team):
    make_staff(db_session, practice, "doc2@a.test", Role.doctor)
    doc2 = morning(db_session, practice, "doc2@a.test")
    appt = book(client, team, at(8)).json()
    r = move(client, team, appt, at(8), practitioner_id=doc2.id)
    assert r.status_code == 200 and r.json()["practitioner_name"] == "doc2@a.test"
    assert "08:00" in free(client, team)
    theirs = make_staff(db_session, make_practice(db_session, "B"), "doc@b.test", Role.doctor)
    assert move(client, team, appt, at(8, 15), practitioner_id=theirs.id).status_code == 404


def test_the_day_before_reminder_asks_the_patient_to_confirm(client, db_session, team):
    appt = book(client, team, at(8)).json()
    now = at(8) - timedelta(hours=20)
    send_reminders(db_session, now=now)
    last = db_session.query(OutboundMessage).order_by(OutboundMessage.created_at.desc()).first()
    assert "confirm" in last.body and last.data["appointment_id"] == appt["id"]


def test_reception_is_told_when_an_open_time_was_just_taken(client, db_session, team):
    """Double-booking on purpose is allowed; clicking an open time that has gone isn't on purpose."""
    book(client, team, at(8))
    pid = client.post(
        "/patients",
        headers=team["desk"],
        json={"first_name": "Thabo", "last_name": "N", "date_of_birth": "1985-01-01"},
    ).json()["patient"]["id"]
    body = {"patient_id": pid, "starts_at": at(8).isoformat(), "practitioner_id": team["doc_id"]}
    r = client.post("/appointments", headers=team["desk"], json={**body, "only_if_open": True})
    assert r.status_code == 409 and "just been taken" in r.json()["detail"]
    assert client.post("/appointments", headers=team["desk"], json=body).status_code == 201
