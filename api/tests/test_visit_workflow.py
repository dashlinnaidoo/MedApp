"""The whole practice visit, in the order it happens:
medical aid verified, reminders, check-in on the patient's phone, the nurse
calls the patient and takes vitals, the doctor consults, scans the paper
script, signs, the patient reads the summary and reception bills the medical aid."""

import base64
from datetime import datetime, timedelta, timezone

from app.jobs import send_reminders
from app.models import Appointment, OutboundMessage, Role, StaffUser

from .conftest import login, make_staff, patient_token
from .test_clinical_billing import setup_team, soon

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def messages(db, patient_id):
    return [m.body for m in db.query(OutboundMessage).filter_by(patient_id=patient_id)]


def test_visit_from_booking_to_medical_aid_claim(client, db_session, practice, monkeypatch):
    h = setup_team(client, db_session, practice)
    me, ph = patient_token(client, practice, monkeypatch, medical_aid_scheme="Discovery Health",
                           medical_aid_number="123456789", dependant_code="00")
    appt = client.post("/appointments", json={"patient_id": me["id"], "starts_at": soon(1)},
                       headers=h["desk"]).json()
    assert any("/calendar/" in b for b in messages(db_session, me["id"]))

    # Reception checks the medical aid against the card before the visit.
    todo = client.get("/patients/to-verify", headers=h["desk"]).json()
    assert [t["patient"]["id"] for t in todo] == [me["id"]]
    v = client.post(f"/patients/{me['id']}/medical-aid/verify", json={"verified": True}, headers=h["desk"])
    assert v.status_code == 200 and v.json()["medical_aid_verified_by"]
    assert client.get("/patients/to-verify", headers=h["desk"]).json() == []
    # Changing the member number means checking again; changing the phone number doesn't.
    client.patch("/portal/me", json={"mobile_number": "0820000001"}, headers=ph)
    assert client.get("/patients/to-verify", headers=h["desk"]).json() == []
    client.patch("/portal/me", json={"medical_aid_number": "999"}, headers=ph)
    assert len(client.get("/patients/to-verify", headers=h["desk"]).json()) == 1
    client.patch("/portal/me", json={"medical_aid_number": "123456789"}, headers=ph)
    client.post(f"/patients/{me['id']}/medical-aid/verify", json={"verified": True}, headers=h["desk"])

    # The patient checks in on their own phone.
    r = client.post(f"/portal/appointments/{appt['id']}/check-in", headers=ph)
    assert r.status_code == 200, r.text
    assert r.json()["appointment"]["status"] == "checked_in" and r.json()["queue_position"] == 1

    # The nurse calls them; the patient's phone is told where to go.
    assert client.post(f"/appointments/{appt['id']}/vitals-done", headers=h["nurse"]).status_code == 422
    r = client.post(f"/appointments/{appt['id']}/call", json={"room": "Room 2"}, headers=h["nurse"])
    assert r.json()["status"] == "with_nurse" and r.json()["called_room"] == "Room 2"
    assert any("Room 2" in b for b in messages(db_session, me["id"]))
    mine = client.get("/portal/appointments", headers=ph).json()
    assert mine[0]["called_to"] == "nurse"

    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["nurse"]).json()
    client.patch(f"/consultations/{c['id']}", json={"vitals": {"bp_systolic": 128, "pulse": 72}},
                 headers=h["nurse"])
    r = client.post(f"/appointments/{appt['id']}/vitals-done", headers=h["nurse"])
    assert r.json()["status"] == "ready_for_doctor"
    queue = client.get("/appointments/queue", headers=h["doc"]).json()
    assert queue[0]["appointment"]["status"] == "ready_for_doctor"

    # The doctor calls them in and carries on in the same consultation, with the vitals.
    r = client.post(f"/appointments/{appt['id']}/call", json={}, headers=h["doc"])
    assert r.json()["status"] == "with_doctor"
    c2 = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["doc"]).json()
    assert c2["id"] == c["id"] and c2["vitals"]["bp_systolic"] == 128

    # Scans of the paper prescription and sick note are kept with this visit.
    for kind in ("prescription", "sick_note"):
        r = client.post(f"/patients/{me['id']}/documents", headers=h["doc"], json={
            "kind": kind, "consultation_id": c["id"],
            "data_base64": base64.b64encode(JPEG).decode()})
        assert r.status_code == 201 and r.json()["consultation_id"] == c["id"]
    scans = client.get(f"/patients/{me['id']}/documents?consultation_id={c['id']}", headers=h["doc"]).json()
    assert len(scans) == 2

    r = client.patch(f"/consultations/{c['id']}", headers=h["doc"], json={
        "diagnoses": [{"code": "J06.9"}], "procedures": [{"code": "0190", "quantity": 1}],
        "notes": "Viral URTI. Chest clear.", "treatment_plan": "Rest and fluids.",
        "bill_to": "medical_aid", "billing_note": "Standard GP consult",
        "procedures_note": "Throat swab, nebuliser"})
    assert r.status_code == 200, r.text
    r = client.post(f"/consultations/{c['id']}/sign", headers=h["doc"])
    assert r.status_code == 200 and "Rest and fluids." in r.json()["patient_summary"]
    assert any("visit summary" in b for b in messages(db_session, me["id"]))

    # The patient reads the summary, but not the doctor's notes.
    visits = client.get("/portal/visits", headers=ph).json()
    assert len(visits) == 1 and "Rest and fluids." in visits[0]["summary"]
    assert "notes" not in visits[0]

    # Reception reads the notes and sends the bill to the medical aid.
    fd = client.get("/front-desk/visits", headers=h["desk"]).json()
    assert fd[0]["notes"] == "Viral URTI. Chest clear." and fd[0]["bill_to"] == "medical_aid"
    assert fd[0]["procedures_note"] == "Throat swab, nebuliser"
    inv = fd[0]["invoice"]
    assert inv["status"] == "draft" and inv["medical_aid_estimate_cents"] == 50000
    r = client.post(f"/invoices/{inv['id']}/send-to-medical-aid", headers=h["desk"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved" and r.json()["claim_status"] == "submitted"
    assert client.post(f"/invoices/{inv['id']}/send-to-medical-aid", headers=h["desk"]).status_code == 409


def test_claim_needs_verified_medical_aid_and_private_billing(client, db_session, practice, monkeypatch):
    h = setup_team(client, db_session, practice)
    me, _ = patient_token(client, practice, monkeypatch, medical_aid_scheme="Bonitas",
                          medical_aid_number="55")
    appt = client.post("/appointments", json={"patient_id": me["id"], "starts_at": soon()},
                       headers=h["desk"]).json()
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["doc"]).json()
    client.patch(f"/consultations/{c['id']}", headers=h["doc"], json={
        "diagnoses": [{"code": "I10"}], "procedures": [{"code": "0190"}], "bill_to": "private"})
    client.post(f"/consultations/{c['id']}/sign", headers=h["doc"])
    inv = client.get("/front-desk/visits", headers=h["desk"]).json()[0]["invoice"]
    assert inv["medical_aid_estimate_cents"] == 0
    r = client.post(f"/invoices/{inv['id']}/send-to-medical-aid", headers=h["desk"])
    assert r.status_code == 422 and "card" in r.json()["detail"]
    r = client.post(f"/invoices/{inv['id']}/bill-patient", headers=h["desk"])
    assert r.json()["status"] == "approved" and r.json()["patient_estimate_cents"] == 50000


def test_calendar_link_and_week_and_day_reminders(client, db_session, practice, monkeypatch):
    h = setup_team(client, db_session, practice)
    me, ph = patient_token(client, practice, monkeypatch)
    # Noon in Johannesburg, so "20 hours later" is always tomorrow whatever time the tests run.
    noon = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=10, minute=0, second=0,
                                                                microsecond=0)
    later = (noon + timedelta(days=5)).isoformat()
    appt = client.post("/appointments", json={"patient_id": me["id"], "starts_at": later},
                       headers=h["desk"]).json()
    path = client.get("/portal/appointments", headers=ph).json()[0]["calendar_path"]
    r = client.get(path)
    assert r.status_code == 200 and "BEGIN:VEVENT" in r.text and "TRIGGER:-P1D" in r.text
    assert client.get(f"/calendar/{appt['id']}.ics?t=wrong").status_code == 404

    db_session.query(OutboundMessage).delete()
    assert send_reminders(db_session, now=noon) == 1  # a week ahead
    assert send_reminders(db_session, now=noon) == 0
    a = db_session.get(Appointment, appt["id"])
    a.starts_at = noon + timedelta(hours=20)
    db_session.commit()
    assert send_reminders(db_session, now=noon) == 1  # the day before
    bodies = messages(db_session, me["id"])
    assert "next week" in bodies[0] and "tomorrow" in bodies[1]
    assert all("/calendar/" in b for b in bodies)



def _walk_in(client, h, mobile, **extra):
    body = {"first_name": "P", "last_name": mobile, "date_of_birth": "1980-01-01", "mobile_number": mobile}
    pid = client.post("/patients", json=body, headers=h["desk"]).json()["patient"]["id"]
    return client.post("/appointments", json={"patient_id": pid, "starts_at": soon(1), **extra},
                       headers=h["desk"]).json()["id"]


def test_a_doctor_sees_one_patient_at_a_time(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    make_staff(db_session, practice, "doc2@a.test", Role.doctor)
    h["doc2"] = login(client, "doc2@a.test")
    first = _walk_in(client, h, "0831110001", source="walk_in")
    second = _walk_in(client, h, "0831110002", source="walk_in")

    r = client.post(f"/appointments/{first}/call", json={}, headers=h["doc"])
    assert r.json()["status"] == "with_doctor"
    # The same doctor can't call in, or open a consultation for, a second patient.
    r = client.post(f"/appointments/{second}/call", json={}, headers=h["doc"])
    assert r.status_code == 409 and "P 0831110001" in r.json()["detail"]
    assert client.post("/consultations", json={"appointment_id": second}, headers=h["doc"]).status_code == 409
    # Another doctor can see the second patient.
    r = client.post(f"/appointments/{second}/call", json={}, headers=h["doc2"])
    assert r.json()["status"] == "with_doctor"

    # Once the first visit is signed, the doctor is free again.
    c = client.post("/consultations", json={"appointment_id": first}, headers=h["doc"]).json()
    client.patch(f"/consultations/{c['id']}", json={"diagnoses": [{"code": "J06.9"}]}, headers=h["doc"])
    assert client.post(f"/consultations/{c['id']}/sign", headers=h["doc"]).status_code == 200
    third = _walk_in(client, h, "0831110003", source="walk_in")
    assert client.post(f"/appointments/{third}/call", json={}, headers=h["doc"]).status_code == 200


def test_reception_cannot_put_two_patients_in_with_one_doctor(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    doc = db_session.query(StaffUser).filter_by(email="doc@a.test").one()
    a = _walk_in(client, h, "0832220001", practitioner_id=doc.id)
    b = _walk_in(client, h, "0832220002", practitioner_id=doc.id)
    ok = client.patch(f"/appointments/{a}/status", json={"status": "with_doctor"}, headers=h["desk"])
    assert ok.status_code == 200
    r = client.patch(f"/appointments/{b}/status", json={"status": "with_doctor"}, headers=h["desk"])
    assert r.status_code == 409
    # Sending the first patient back to the waiting room frees the doctor.
    client.patch(f"/appointments/{a}/status", json={"status": "checked_in"}, headers=h["desk"])
    assert client.patch(f"/appointments/{b}/status", json={"status": "with_doctor"},
                        headers=h["desk"]).status_code == 200
