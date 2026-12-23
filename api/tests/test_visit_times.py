"""When each step of a visit happened, the waiting report, and what the nurse should prepare."""

from datetime import datetime, timedelta, timezone

from app.models import Appointment, AuditLog, StaffDevice, StaffUser
from app.services import day_bounds
from app.visit_flow import stamp

from .conftest import login, make_practice, make_staff, patient_token
from .test_clinical_billing import booked_patient, setup_team
from .test_messages import expo  # noqa: F401  (a fixture)

T0 = day_bounds(datetime.now(timezone.utc))[0] + timedelta(hours=9)


def fresh(db, appt_id) -> Appointment:
    db.expire_all()
    return db.get(Appointment, appt_id)


def set_status(client, h, appt_id, status, who="desk"):
    r = client.patch(f"/appointments/{appt_id}/status", json={"status": status}, headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()


def test_a_whole_visit_is_timed(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    set_status(client, h, appt["id"], "checked_in")
    client.post(f"/appointments/{appt['id']}/call", json={}, headers=h["nurse"])
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["nurse"]).json()
    client.patch(f"/consultations/{c['id']}", json={"vitals": {"pulse": 70}}, headers=h["nurse"])
    client.post(f"/appointments/{appt['id']}/vitals-done", headers=h["nurse"])
    client.post(f"/appointments/{appt['id']}/call", json={}, headers=h["doc"])
    client.patch(f"/consultations/{c['id']}", json={"bill_to": "private"}, headers=h["doc"])
    assert client.post(f"/consultations/{c['id']}/sign", headers=h["doc"]).status_code == 200
    a = fresh(db_session, appt["id"])
    steps = [a.checked_in_at, a.with_nurse_at, a.ready_at, a.with_doctor_at, a.completed_at]
    assert None not in steps and steps == sorted(steps)


def test_straight_to_the_doctor_has_no_nurse_time(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    set_status(client, h, appt["id"], "checked_in")
    client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["doc"])
    a = fresh(db_session, appt["id"])
    assert a.with_doctor_at and a.with_nurse_at is None and a.ready_at is None


def test_a_walk_in_starts_waiting_at_once(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid, _ = booked_patient(client, h)
    r = client.post("/appointments", headers=h["desk"], json={
        "patient_id": pid, "starts_at": datetime.now(timezone.utc).isoformat(), "source": "walk_in"})
    assert r.status_code == 201 and fresh(db_session, r.json()["id"]).checked_in_at


def test_sent_back_to_the_waiting_room_keeps_the_first_times(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    set_status(client, h, appt["id"], "checked_in")
    client.post(f"/appointments/{appt['id']}/call", json={}, headers=h["doc"])
    before = fresh(db_session, appt["id"])
    arrived, seen = before.checked_in_at, before.with_doctor_at
    set_status(client, h, appt["id"], "checked_in")
    client.post(f"/appointments/{appt['id']}/call", json={}, headers=h["doc"])
    a = fresh(db_session, appt["id"])
    assert (a.checked_in_at, a.with_doctor_at) == (arrived, seen)


def test_undoing_a_check_in_clears_the_clock(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    set_status(client, h, appt["id"], "checked_in")
    set_status(client, h, appt["id"], "booked")
    assert fresh(db_session, appt["id"]).checked_in_at is None


# --- the report ---------------------------------------------------------------


def timed(db, practice, appt_id, doctor_email, arrived, nurse=None, ready=None, doctor=None):
    a = db.get(Appointment, appt_id)
    a.practitioner_id = db.query(StaffUser).filter_by(practice_id=practice.id, email=doctor_email).one().id
    a.starts_at = a.checked_in_at = arrived
    for column, minutes in (("with_nurse_at", nurse), ("ready_at", ready), ("with_doctor_at", doctor)):
        setattr(a, column, None if minutes is None else arrived + timedelta(minutes=minutes))
    db.commit()


def visits(client, h, n):
    return [booked_patient(client, h, first_name=f"P{i}", id_number=None, mobile_number=f"08200001{i:02d}",
                           last_name=f"L{i}")[1]["id"] for i in range(n)]


def report(client, h, who="mgr", **days):
    day = T0.date().isoformat()
    return client.get("/reports/waiting", params={"from": day, "to": day, **days}, headers=h[who])


def test_the_waiting_report(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    from app.models import Role
    make_staff(db_session, practice, "doc2@a.test", Role.doctor)
    a, b, c, old = visits(client, h, 4)
    timed(db_session, practice, a, "doc@a.test", T0, nurse=10, ready=15, doctor=30)
    timed(db_session, practice, b, "doc@a.test", T0 + timedelta(minutes=5), nurse=20, ready=30, doctor=50)
    timed(db_session, practice, c, "doc2@a.test", T0 + timedelta(hours=2), doctor=8)  # no nurse
    timed(db_session, practice, old, "doc@a.test", T0)  # from before the times were kept
    r = report(client, h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["nurse"] == {"visits": 2, "average_minutes": 15, "longest_minutes": 20}
    assert body["doctor"] == {"visits": 3, "average_minutes": 29, "longest_minutes": 50}
    rows = {x["name"]: x for x in body["by_doctor"]}
    assert rows["doc@a.test"]["doctor"]["average_minutes"] == 40
    assert rows["doc2@a.test"]["doctor"]["average_minutes"] == 8
    assert rows["doc2@a.test"]["nurse"]["visits"] == 0
    assert [(x["name"], x["doctor"]["visits"]) for x in body["by_hour"]] == [("09:00", 2), ("11:00", 1)]
    # Nothing is made up for a period without visits.
    empty = report(client, h, **{"from": "2020-01-01", "to": "2020-01-31"}).json()
    assert empty["doctor"] == {"visits": 0, "average_minutes": None, "longest_minutes": None}


def test_who_may_read_the_waiting_report(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    assert [report(client, h, who).status_code for who in ("desk", "doc", "bill")] == [403] * 3
    assert report(client, h, to="2020-01-01").status_code == 422
    # Another practice's visits are never counted.
    [a] = visits(client, h, 1)
    timed(db_session, practice, a, "doc@a.test", T0, doctor=30)
    other = make_practice(db_session, "B")
    from app.models import Role
    make_staff(db_session, other, "mgr@b.test", Role.practice_manager)
    h["other"] = login(client, "mgr@b.test")
    assert report(client, h, "other").json()["doctor"]["visits"] == 0


# --- what the nurse should have ready -------------------------------------------


def test_the_nurse_is_told_what_to_prepare(client, db_session, practice, expo):  # noqa: F811
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    nurse = db_session.query(StaffUser).filter_by(email="nurse@a.test").one()
    db_session.add(StaffDevice(practice_id=practice.id, staff_id=nurse.id,
                               push_token="ExponentPushToken[nurse]"))
    db_session.commit()
    url = f"/appointments/{appt['id']}/nurse-prep"
    assert client.put(url, json={"text": "Fasting glucose"}, headers=h["bill"]).status_code == 403
    r = client.put(url, json={"text": "  Fasting glucose "}, headers=h["desk"])
    assert r.status_code == 200 and r.json()["nurse_prep"] == "Fasting glucose"
    assert expo.sent == []
    set_status(client, h, appt["id"], "checked_in")
    set_status(client, h, appt["id"], "checked_in")  # a double tap
    assert len(expo.sent) == 1
    assert "glucose" not in str(expo.sent).lower() and expo.sent[0]["to"] == "ExponentPushToken[nurse]"
    day = client.get("/appointments", params={"day": appt["starts_at"]}, headers=h["nurse"]).json()
    assert day[0]["nurse_prep"] == "Fasting glucose"
    assert db_session.query(AuditLog).filter_by(action="nurse_prep").one().detail == {}
    # The consultation screen asks for this one visit.
    one = client.get(f"/appointments/{appt['id']}", headers=h["nurse"])
    assert one.status_code == 200 and one.json()["nurse_prep"] == "Fasting glucose"
    assert client.get(f"/appointments/{appt['id']}", headers=h["bill"]).status_code == 403


def test_nurse_prep_stays_in_the_practice(client, db_session, practice, monkeypatch):
    h = setup_team(client, db_session, practice)
    me, sarah = patient_token(client, practice, monkeypatch)
    appt = client.post("/appointments", headers=h["desk"], json={
        "patient_id": me["id"], "starts_at": (T0 + timedelta(days=3)).isoformat()}).json()
    client.put(f"/appointments/{appt['id']}/nurse-prep", json={"text": "HIV test"}, headers=h["doc"])
    mine = client.get("/portal/appointments", headers=sarah).json()
    assert len(mine) == 1 and "nurse_prep" not in mine[0]
    other = make_practice(db_session, "B")
    make_staff(db_session, other, "rec@b.test")
    assert client.put(f"/appointments/{appt['id']}/nurse-prep", json={"text": "x"},
                      headers=login(client, "rec@b.test")).status_code == 404
    assert client.get(f"/appointments/{appt['id']}", headers=login(client, "rec@b.test")).status_code == 404


def test_stamp_keeps_the_first_time():
    from app.models import AppointmentStatus
    a = Appointment(status=AppointmentStatus.checked_in)
    stamp(a, AppointmentStatus.with_nurse, T0)
    stamp(a, AppointmentStatus.with_nurse, T0 + timedelta(minutes=5))
    assert a.with_nurse_at == T0 and a.status == AppointmentStatus.with_nurse
