"""What is holding a patient up, how long they will wait, and one message when a doctor runs late."""

from datetime import date, datetime, timedelta, timezone

import pytest

from app import delays
from app.models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Consultation,
    ContactChannel,
    OutboundMessage,
    Patient,
    PracticeForm,
    Role,
    StaffUser,
)
from app.services import day_bounds, estimate_wait, new_reference, place_in_line, waiting_queue

from .conftest import add_all_day_schedule, login, make_practice, make_staff, patient_token
from .test_clinical_billing import setup_team

S = AppointmentStatus
NOW = day_bounds(datetime.now(timezone.utc))[0] + timedelta(hours=10)  # 10:00 today, at the practice


@pytest.fixture()
def team(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    make_staff(db_session, practice, "doc2@a.test", Role.doctor)
    h["doc2"] = login(client, "doc2@a.test")
    for who in ("doc", "doc2", "nurse"):
        h[who + "_id"] = db_session.query(StaffUser).filter_by(email=f"{who}@a.test").one().id
    for who in ("doc", "doc2"):
        add_all_day_schedule(db_session, practice, db_session.get(StaffUser, h[who + "_id"]))
    h["practice"] = practice
    return h


def here(db, h, name, status=S.checked_in, doctor="doc", start=0, arrived=None, minutes=15, patient=None,
         **kw):
    """A visit that starts so many minutes from NOW."""
    if patient is None:
        patient = Patient(practice_id=h["practice"].id, first_name=name, last_name="X",
                          date_of_birth=date(1980, 1, 1), popia_consent_at=NOW, mobile_number=None)
        db.add(patient)
        db.flush()
    a = Appointment(practice_id=h["practice"].id, patient_id=patient.id, reference=new_reference(),
                    practitioner_id=h[f"{doctor}_id"] if doctor else None, source=BookingSource.reception,
                    starts_at=NOW + timedelta(minutes=start), duration_minutes=minutes, status=status, **kw)
    if status not in (S.booked, S.confirmed):
        a.checked_in_at = NOW + timedelta(minutes=start - 10 if arrived is None else arrived)
    db.add(a)
    db.commit()
    return a


def wait(db, h, a, now=NOW):
    q = waiting_queue(db, h["practice"].id)
    return place_in_line(db, q, a), estimate_wait(db, q, a, now)


def test_only_the_same_doctors_patients_are_counted(client, db_session, team):
    here(db_session, team, "First", arrived=-30)
    here(db_session, team, "Other doctor", doctor="doc2", arrived=-25, minutes=45)
    me = here(db_session, team, "Me", arrived=-5)
    assert wait(db_session, team, me) == (2, 15)


def test_the_visit_going_on_now_counts_for_what_is_left(client, db_session, team):
    now_in = here(db_session, team, "Inside", S.with_doctor, minutes=30,
                  with_doctor_at=NOW - timedelta(minutes=10))
    me = here(db_session, team, "Me")
    other = here(db_session, team, "Other", doctor="doc2")
    assert wait(db_session, team, me) == (1, 20)
    assert wait(db_session, team, other) == (1, 0)
    # A visit that runs over isn't finished: a few minutes more, never less than none.
    assert wait(db_session, team, me, NOW + timedelta(hours=1)) == (1, 5)
    # Sent back and called in again: the clock runs from the last call.
    now_in.called_to, now_in.called_at = "doctor", NOW
    db_session.commit()
    assert wait(db_session, team, me) == (1, 30)
    # Left open since yesterday: nobody waits for that.
    now_in.starts_at -= timedelta(days=1)
    db_session.commit()
    assert wait(db_session, team, me) == (1, 0)


def test_no_doctor_chosen(client, db_session, team):
    here(db_session, team, "First", arrived=-30, minutes=20)
    here(db_session, team, "Second", doctor="doc2", arrived=-25, minutes=20)
    walk_in = here(db_session, team, "Anyone", doctor=None, arrived=-5)
    assert wait(db_session, team, walk_in) == (3, 20)  # two doctors share the 40 minutes


def test_the_patient_sees_their_place(client, db_session, team, practice, monkeypatch):
    me, sarah = patient_token(client, practice, monkeypatch)
    here(db_session, team, "First", arrived=-30)
    mine = here(db_session, team, "", patient=db_session.get(Patient, me["id"]), arrived=-5)
    assert client.get("/portal/waiting", headers=sarah).json() == [
        {"appointment_id": mine.id, "patient_name": "Sarah Example", "status": "checked_in", "place": 2,
         "minutes": 15}]
    mine.status = S.with_doctor
    db_session.commit()
    assert client.get("/portal/waiting", headers=sarah).json() == []


# --- what is holding them up -----------------------------------------------------


def blockers(client, h, a, who="desk"):
    r = client.get(f"/appointments/{a.id}/blockers", headers=h[who])
    assert r.status_code == 200, r.text
    return [b["key"] for b in r.json()]


def holding_up(client, h, a):
    day = client.get("/appointments", headers=h["desk"]).json()
    return next(x for x in day if x["id"] == a.id)["holding_up"]


def test_each_thing_that_holds_a_patient_up(client, db_session, team):
    a = here(db_session, team, "Sarah")
    assert blockers(client, team, a) == ["vitals"] and holding_up(client, team, a) == "Vitals not done"
    a.patient.medical_aid_scheme, a.patient.medical_aid_number = "Bonitas", "B1"
    db_session.add(PracticeForm(practice_id=team["practice"].id, title="Health", questions=[],
                                applies_to="all"))
    db_session.commit()
    assert blockers(client, team, a) == ["medical_aid", "forms", "vitals"]
    assert holding_up(client, team, a) == "Medical aid not verified, forms not filled in, vitals not done"
    db_session.add(Consultation(practice_id=team["practice"].id, patient_id=a.patient_id, appointment_id=a.id,
                                vitals={"pulse": 70}))
    a.patient.medical_aid_verified_at, a.status = NOW, S.ready_for_doctor
    db_session.query(PracticeForm).delete()
    db_session.commit()
    assert blockers(client, team, a) == [] and holding_up(client, team, a) is None
    here(db_session, team, "Inside", S.with_doctor, doctor="doc2")
    assert blockers(client, team, a) == []  # another doctor's patient
    here(db_session, team, "Inside", S.with_doctor)
    assert blockers(client, team, a) == ["doctor_busy"]


def test_a_practice_without_a_nurse_does_not_wait_for_vitals(client, db_session, team):
    a = here(db_session, team, "Sarah")
    db_session.get(StaffUser, team["nurse_id"]).is_active = False
    db_session.commit()
    assert blockers(client, team, a) == []


def sign(client, h, a, bill_to="private"):
    c = client.post("/consultations", json={"appointment_id": a.id}, headers=h["doc"]).json()
    client.patch(f"/consultations/{c['id']}", headers=h["doc"], json={
        "bill_to": bill_to, "procedures": [{"code": "0190"}], "diagnoses": [{"code": "I10"}]})
    assert client.post(f"/consultations/{c['id']}/sign", headers=h["doc"]).status_code == 200


def test_after_the_doctor_the_bill_and_the_payment(client, db_session, team):
    a = here(db_session, team, "Sarah")
    sign(client, team, a)
    assert blockers(client, team, a) == ["bill"] and holding_up(client, team, a) == "Waiting for the bill"
    [v] = client.get("/front-desk/visits", headers=team["desk"]).json()
    client.post(f"/invoices/{v['invoice']['id']}/bill-patient", headers=team["desk"])
    assert blockers(client, team, a) == ["payment"] and holding_up(client, team, a) == "Payment due"
    client.post(f"/invoices/{v['invoice']['id']}/payments", headers=team["desk"],
                json={"amount_cents": 50000, "method": "cash"})
    assert blockers(client, team, a) == []
    free = here(db_session, team, "Free")
    sign(client, team, free, "no_charge")
    assert blockers(client, team, free) == []


def test_money_the_medical_aid_still_has_to_pay_holds_nobody_up(client, db_session, team):
    a = here(db_session, team, "Sarah")
    a.patient.medical_aid_scheme, a.patient.medical_aid_number = "Bonitas", "B1"
    a.patient.dependant_code, a.patient.medical_aid_verified_at = "00", NOW
    db_session.commit()
    sign(client, team, a, "medical_aid")
    [v] = client.get("/front-desk/visits", headers=team["desk"]).json()
    r = client.post(f"/invoices/{v['invoice']['id']}/send-to-medical-aid", headers=team["desk"],
                    json={"via": "website", "reference": "1"})
    assert r.status_code == 200, r.text
    assert blockers(client, team, a) == []


def test_people_who_are_not_here_have_nothing_holding_them_up(client, db_session, team):
    assert holding_up(client, team, here(db_session, team, "Later", S.booked, start=60)) is None
    a = here(db_session, team, "Sarah")
    make_staff(db_session, make_practice(db_session, "B"), "rec@b.test")
    other = login(client, "rec@b.test")
    assert client.get(f"/appointments/{a.id}/blockers", headers=other).status_code == 404
    assert client.get(f"/appointments/{a.id}/blockers", headers=team["bill"]).status_code == 403


# --- running late ------------------------------------------------------------------


def told(db):
    return [m for m in db.query(OutboundMessage).all() if m.title == "Running late"]


def test_ten_late_patients_get_one_message_each(client, db_session, team):
    here(db_session, team, "Inside", S.with_doctor, minutes=45, with_doctor_at=NOW)
    coming = [here(db_session, team, f"P{i}", S.booked, start=15 + 10 * i, minutes=10) for i in range(10)]
    here(db_session, team, "Tomorrow", S.booked, start=24 * 60)
    fine = here(db_session, team, "Other doctor", S.booked, doctor="doc2", start=15)
    assert delays.run(db_session, NOW) == 10
    for minute in range(1, 4):
        assert delays.run(db_session, NOW + timedelta(minutes=minute)) == 0
    assert sorted(m.patient_id for m in told(db_session)) == sorted(a.patient_id for a in coming)
    assert fine.delay_notified_at is None
    m = next(m for m in told(db_session) if m.patient_id == coming[0].patient_id)
    assert "about 30 minutes late" in m.body and m.data["type"] == "appointment"


def test_who_hears_about_a_delay(client, db_session, team):
    here(db_session, team, "Inside", S.with_doctor, minutes=60, with_doctor_at=NOW)
    here(db_session, team, "Waiting", arrived=-5)
    far = here(db_session, team, "Far", S.booked, start=125)
    soon = here(db_session, team, "Soon", S.confirmed, start=30)
    here(db_session, team, "Didn't come", S.booked, start=-40)
    paper = here(db_session, team, "Paper", S.booked, start=45)
    paper.patient.contact_channel = ContactChannel.in_person
    db_session.commit()
    assert delays.run(db_session, NOW) == 1
    assert [m.patient_id for m in told(db_session)] == [soon.patient_id] and far.delay_notified_at is None


def test_a_little_late_is_not_worth_a_message(client, db_session, team):
    here(db_session, team, "Inside", S.with_doctor, minutes=34, with_doctor_at=NOW)
    here(db_session, team, "Soon", S.booked, start=15)
    assert delays.run(db_session, NOW) == 0
    # Someone who came early for a later time doesn't push the earlier bookings back.
    here(db_session, team, "Early bird", start=100, arrived=-5, minutes=60)
    assert delays.run(db_session, NOW) == 0
