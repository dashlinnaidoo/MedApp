"""Doctors control when they can be booked, and holidays are closed."""

from datetime import date, datetime, timedelta, timezone

import pytest

from app.holidays import public_holidays
from app.jobs import send_reminders
from app.models import Appointment, AppointmentStatus, Role
from app.scheduling import local_day

from .conftest import add_all_day_schedule, login, make_staff, patient_token

HOURS = {"start_time": "08:00", "end_time": "12:00", "slot_minutes": 30}


@pytest.fixture()
def team(client, db_session, practice):
    people = {"desk": Role.receptionist, "doc": Role.doctor, "doc2": Role.doctor,
              "mgr": Role.practice_manager}
    users = {k: make_staff(db_session, practice, f"{k}@a.test", r) for k, r in people.items()}
    for k in ("doc", "doc2"):
        add_all_day_schedule(db_session, practice, users[k])
    return {"id": {k: u.id for k, u in users.items()}, **{k: login(client, f"{k}@a.test") for k in people}}


def in_days(n):
    return local_day(datetime.now(timezone.utc)) + timedelta(days=n)


def times(client, team, day, doc="doc"):
    return client.get("/availability", headers=team["desk"],
                      params={"practitioner_id": team["id"][doc], "day": day.isoformat()}).json()


def why(client, team, day, doc="doc"):
    return client.get("/availability/closed", headers=team["desk"],
                      params={"practitioner_id": team["id"][doc], "day": day.isoformat()}).json()["reason"]


def day_off(client, team, first, last=None, who="doc", as_="doc", **extra):
    return client.post("/days-off", headers=team[as_], json={
        "practitioner_id": team["id"][who] if who else None,
        "first_day": first.isoformat(), "last_day": (last or first).isoformat(), **extra})


def register(client, team, first="Thabo", **extra):
    return client.post("/patients", headers=team["desk"], json={
        "first_name": first, "last_name": "Nkosi", "date_of_birth": "1985-11-20", **extra})


def book(client, team, pid, starts_at, doc="doc", **extra):
    return client.post("/appointments", headers=team["desk"], json={
        "patient_id": pid, "starts_at": starts_at, "practitioner_id": team["id"][doc], **extra})


def test_public_holidays_follow_the_act():
    y = public_holidays(2027)
    assert len(y) == 14  # 12 in the Act, and two that fall on a Sunday
    assert y[date(2027, 3, 26)] == "Good Friday" and y[date(2027, 3, 29)] == "Family Day"
    assert y[date(2027, 3, 22)] == "Human Rights Day (observed)"
    assert date(2026, 12, 25) in public_holidays(2026)
    assert public_holidays(2024)[date(2024, 3, 29)] == "Good Friday"


@pytest.mark.public_holidays
def test_holidays_are_closed_unless_the_doctor_works_them(client, team):
    today = in_days(0)
    holiday, name = next((d, n) for y in (today.year, today.year + 1)
                         for d, n in public_holidays(y).items() if d > in_days(1))
    assert times(client, team, holiday) == []
    assert name in why(client, team, holiday)
    pid = register(client, team).json()["patient"]["id"]
    r = book(client, team, pid, f"{holiday}T10:00:00")
    assert r.status_code == 409 and name in r.json()["detail"]

    url = f"/staff/{team['id']['doc']}/public-holidays"
    assert client.put(url, headers=team["doc"], json={"works_public_holidays": True}).status_code == 200
    assert times(client, team, holiday)
    assert times(client, team, holiday, "doc2") == []  # only for the doctor who chose it


def test_doctor_takes_days_off_and_back(client, team):
    r = day_off(client, team, in_days(3), in_days(5), reason="Family leave")
    assert r.status_code == 201, r.text
    assert times(client, team, in_days(2)) and times(client, team, in_days(6))
    assert all(times(client, team, in_days(n)) == [] for n in (3, 4, 5))
    assert times(client, team, in_days(4), "doc2")
    assert "away" in why(client, team, in_days(4)) and "Family" not in why(client, team, in_days(4))
    assert day_off(client, team, in_days(4)).status_code == 409  # already off

    cal = client.get(f"/staff/{team['id']['doc']}/calendar", headers=team["doc"]).json()
    assert [d["reason"] for d in cal["days_off"]] == ["Family leave"]
    assert client.delete(f"/days-off/{r.json()['id']}", headers=team["doc"]).status_code == 204
    assert times(client, team, in_days(4))


def test_day_off_dates_must_make_sense(client, team):
    assert day_off(client, team, in_days(5), in_days(3)).status_code == 422
    assert day_off(client, team, in_days(-5), in_days(-3)).status_code == 422
    assert day_off(client, team, in_days(1), in_days(900)).status_code == 422


def test_each_doctor_controls_only_their_own_calendar(client, team):
    doc2 = team["id"]["doc2"]
    assert day_off(client, team, in_days(3), who="doc2").status_code == 403
    assert day_off(client, team, in_days(3), as_="desk").status_code == 403
    assert client.put(f"/staff/{doc2}/schedule", headers=team["doc"], json=[]).status_code == 403
    assert client.put(f"/staff/{doc2}/public-holidays", headers=team["doc"],
                      json={"works_public_holidays": True}).status_code == 403
    theirs = day_off(client, team, in_days(3), who="doc2", as_="mgr")
    assert theirs.status_code == 201
    assert client.delete(f"/days-off/{theirs.json()['id']}", headers=team["doc"]).status_code == 403


def test_doctor_sets_working_days_and_visit_length(client, team):
    url = f"/staff/{team['id']['doc']}/schedule"
    works = in_days(3)
    saved = client.put(url, headers=team["doc"], json=[{"weekday": works.weekday(), **HOURS}])
    assert saved.status_code == 200
    slots = times(client, team, works)
    assert len(slots) == 8
    assert times(client, team, in_days(4)) == []
    assert "doesn't work on" in why(client, team, in_days(4))
    pid = register(client, team).json()["patient"]["id"]
    assert book(client, team, pid, slots[0]).json()["duration_minutes"] == 30
    twice = [{"weekday": 0, **HOURS}, {"weekday": 0, **HOURS, "start_time": "11:00", "end_time": "13:00"}]
    assert "overlap" in client.put(url, headers=team["doc"], json=twice).json()["detail"]


def test_only_the_manager_closes_the_whole_practice(client, team):
    assert day_off(client, team, in_days(3), who=None).status_code == 403
    r = day_off(client, team, in_days(3), who=None, as_="mgr", reason="Election day")
    assert r.status_code == 201
    assert times(client, team, in_days(3)) == [] == times(client, team, in_days(3), "doc2")
    assert why(client, team, in_days(3)) == "The practice is closed on this day."
    assert len(client.get("/days-off", headers=team["desk"]).json()) == 1
    assert client.delete(f"/days-off/{r.json()['id']}", headers=team["doc"]).status_code == 403


def test_patients_booked_on_a_new_day_off_are_listed_and_moved(client, team, db_session):
    pid = register(client, team, mobile_number="0820001111").json()["patient"]["id"]
    old = book(client, team, pid, times(client, team, in_days(1))[40]).json()
    assert client.get("/appointments/to-move", headers=team["desk"]).json() == []
    day_off(client, team, in_days(1))
    assert [a["id"] for a in client.get("/appointments/to-move", headers=team["desk"]).json()] == [old["id"]]
    assert client.get("/appointments/to-move", headers=team["doc2"]).json() == []
    # They must not be told to come in on a day the doctor is away.
    assert send_reminders(db_session, now=datetime.fromisoformat(old["starts_at"]) - timedelta(hours=2)) == 0

    new = book(client, team, pid, times(client, team, in_days(2))[40], replaces_id=old["id"])
    assert new.status_code == 201, new.text
    assert db_session.get(Appointment, old["id"]).status == AppointmentStatus.cancelled
    assert client.get("/appointments/to-move", headers=team["desk"]).json() == []
    again = book(client, team, pid, times(client, team, in_days(3))[40], replaces_id=old["id"])
    assert again.status_code == 409


def test_no_walk_in_for_a_doctor_who_is_away(client, team):
    pid = register(client, team).json()["patient"]["id"]
    now = datetime.now(timezone.utc).isoformat()
    day_off(client, team, in_days(0))
    assert book(client, team, pid, now, source="walk_in").status_code == 409
    assert book(client, team, pid, now, "doc2", source="walk_in").status_code == 201
    twice = book(client, team, pid, now, "doc2", source="walk_in")
    assert twice.status_code == 409 and "already here" in twice.json()["detail"]


def test_one_patient_cannot_be_in_two_places(client, team, practice, monkeypatch):
    _, h = patient_token(client, practice, monkeypatch)
    slot, later = (times(client, team, in_days(2))[i] for i in (40, 41))

    def tap(doc, at):
        return client.post("/portal/appointments", headers=h,
                           json={"starts_at": at, "practitioner_id": team["id"][doc]})
    first = tap("doc", slot)
    assert first.status_code == 201
    r = tap("doc2", slot)
    assert r.status_code == 409 and "already has a visit" in r.json()["detail"]
    assert tap("doc2", later).status_code == 201
    # Moving to another doctor at the same time is not a clash with itself.
    pid = first.json()["patient_id"]
    client.post(f"/portal/appointments/{first.json()['id']}/cancel", headers=h)
    a = book(client, team, pid, slot).json()
    assert book(client, team, pid, slot, "doc2").status_code == 409
    assert book(client, team, pid, slot, "doc2", replaces_id=a["id"]).status_code == 201


def test_patient_sees_why_a_day_is_closed(client, team, practice, monkeypatch):
    _, h = patient_token(client, practice, monkeypatch)
    day_off(client, team, in_days(2), reason="Operation")
    q = {"practitioner_id": team["id"]["doc"], "day": in_days(2).isoformat()}
    assert client.get("/portal/availability", params=q, headers=h).json() == []
    assert client.get("/portal/availability/closed", params=q, headers=h).json()["reason"] == \
        "doc@a.test is away on this day."


def test_one_sign_in_number_per_adult(client, team):
    owner = register(client, team, mobile_number="0820001111").json()["patient"]
    r = register(client, team, "Maria", mobile_number="082 000 1111")
    assert r.status_code == 409 and "Thabo Nkosi" in r.json()["detail"]
    child = register(client, team, "Lebo", mobile_number="0820001111", guardian_patient_id=owner["id"])
    assert child.status_code == 201
    shared = register(client, team, "Maria", contact_channel="proxy", proxy_name="Thabo",
                      proxy_mobile="0820001111").json()["patient"]
    url = f"/patients/{shared['id']}"
    assert client.patch(url, headers=team["desk"], json={"mobile_number": "0820001111"}).status_code == 409
    # Saving the owner's form without changing the number still works.
    assert client.patch(f"/patients/{owner['id']}", headers=team["desk"],
                        json={"mobile_number": "0820001111", "address": "1 Main Rd"}).status_code == 200


def test_consent_can_be_recorded_later(client, team):
    p = register(client, team).json()["patient"]
    assert p["popia_consent_at"] is None
    url = f"/patients/{p['id']}"
    done = client.patch(url, headers=team["desk"], json={"popia_consent": True}).json()["popia_consent_at"]
    assert done
    assert client.patch(url, headers=team["desk"], json={"address": "x"}).json()["popia_consent_at"] == done


def test_changing_working_days_lists_patients_booked_outside_them(client, team):
    day = in_days(3)
    pid = register(client, team).json()["patient"]["id"]
    book(client, team, pid, f"{day}T10:00:00")
    url = f"/staff/{team['id']['doc']}/schedule"

    def left():
        return len(client.get("/appointments/to-move", headers=team["desk"]).json())
    client.put(url, headers=team["doc"], json=[{"weekday": day.weekday(), **HOURS}])
    assert left() == 0
    client.put(url, headers=team["doc"], json=[{"weekday": day.weekday(), **HOURS, "start_time": "11:00"}])
    assert left() == 1
    client.put(url, headers=team["doc"], json=[])
    assert left() == 1
