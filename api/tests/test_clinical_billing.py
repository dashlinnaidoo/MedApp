from datetime import datetime, timedelta, timezone

from app.jobs import send_reminders
from app.models import OutboundMessage, Role, StaffUser, Tariff

from .conftest import add_all_day_schedule, login, make_staff, patient_token

PATIENT = {"first_name": "Joseph", "last_name": "Sample", "date_of_birth": "1948-09-02",
           "id_number": "4809020000000", "medical_aid_scheme": "Demo", "medical_aid_number": "M1",
           "mobile_number": "0825550000"}


def soon(minutes=30):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def setup_team(client, db, practice):
    for email, role in [("doc@a.test", Role.doctor), ("nurse@a.test", Role.nurse),
                        ("bill@a.test", Role.billing_admin), ("mgr@a.test", Role.practice_manager),
                        ("desk@a.test", Role.receptionist)]:
        make_staff(db, practice, email, role)
    # Medical aid claims need both numbers.
    practice.bhf_practice_number = "1234567"
    db.query(StaffUser).filter_by(practice_id=practice.id, role=Role.doctor).one().hpcsa_number = "MP0000001"
    db.add(Tariff(practice_id=practice.id, code="0190", description="GP consultation",
                  amount_cents=50000))
    db.commit()
    return {k: login(client, f"{k}@a.test") for k in ("doc", "nurse", "bill", "mgr", "desk")}


def booked_patient(client, h, **changes):
    pid = client.post("/patients", json={**PATIENT, **changes}, headers=h["desk"]).json()["patient"]["id"]
    appt = client.post("/appointments", json={"patient_id": pid, "starts_at": soon()},
                       headers=h["desk"]).json()
    return pid, appt


def test_full_visit_from_vitals_to_paid_invoice(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid, appt = booked_patient(client, h)

    # Nurse starts the consultation and records vitals, but can't diagnose.
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["nurse"]).json()
    r = client.patch(f"/consultations/{c['id']}", json={"vitals": {"bp_systolic": 150, "bp_diastolic": 95,
                                                                    "pulse": 80}}, headers=h["nurse"])
    assert r.status_code == 200
    r = client.patch(f"/consultations/{c['id']}", json={"diagnoses": [{"code": "I10"}]},
                     headers=h["nurse"])
    assert r.status_code == 403
    # Receptionists can't read clinical notes at all.
    assert client.get(f"/consultations/{c['id']}", headers=h["desk"]).status_code == 403

    # Doctor: invalid code rejected, valid code accepted, signing creates a draft invoice.
    assert client.patch(f"/consultations/{c['id']}", json={"diagnoses": [{"code": "XX9"}]},
                        headers=h["doc"]).status_code == 422
    r = client.patch(f"/consultations/{c['id']}", json={
        "diagnoses": [{"code": "I10"}], "procedures": [{"code": "0190"}],
        "prescriptions": [{"medicine": "Amlodipine 5mg", "dose": "1 daily"}],
    }, headers=h["doc"]).json()
    assert r["diagnoses"][0]["description"] == "Essential (primary) hypertension"
    signed = client.post(f"/consultations/{c['id']}/sign", headers=h["doc"]).json()
    assert signed["status"] == "signed"

    # Amending a signed note needs a reason, and every version is kept.
    assert client.patch(f"/consultations/{c['id']}", json={"follow_up": "2 weeks"},
                        headers=h["doc"]).status_code == 422
    client.patch(f"/consultations/{c['id']}", json={"follow_up": "2 weeks",
                                                    "amendment_reason": "Added follow-up"}, headers=h["doc"])
    versions = client.get(f"/consultations/{c['id']}/versions", headers=h["doc"]).json()
    assert [v["version"] for v in versions] == [1, 2, 3, 4]
    assert versions[-1]["reason"] == "Added follow-up"
    assert client.get(f"/patients/{pid}/consultations", headers=h["doc"]).json()[0]["id"] == c["id"]

    # Billing: draft invoice priced from the tariff, with the ICD-10 code.
    inv = client.get("/invoices", params={"status": "draft"}, headers=h["bill"]).json()[0]
    assert inv["total_cents"] == 50000 and inv["icd10_codes"] == ["I10"]
    assert inv["medical_aid_estimate_cents"] == 50000
    assert client.post(f"/invoices/{inv['id']}/payments", json={"amount_cents": 100, "method": "cash"},
                       headers=h["desk"]).status_code == 409  # not approved yet
    client.post(f"/invoices/{inv['id']}/approve", headers=h["doc"])

    pay = {"amount_cents": 20000, "method": "card", "reference": "TX1"}
    assert client.post(f"/invoices/{inv['id']}/payments", json=pay, headers=h["desk"]).status_code == 200
    assert client.post(f"/invoices/{inv['id']}/payments", json=pay, headers=h["desk"]).status_code == 409
    assert client.post(f"/invoices/{inv['id']}/payments", json={"amount_cents": 99999, "method": "eft"},
                       headers=h["desk"]).status_code == 409
    out = client.get("/invoices", params={"outstanding": True}, headers=h["desk"]).json()
    assert out[0]["balance_cents"] == 30000

    cash = client.get("/reports/cash-up", headers=h["desk"]).json()
    assert cash["by_method"] == {"card": 20000} and cash["billed_cents"] == 50000
    assert client.get("/reports/aged-debt", headers=h["bill"]).json()["current"] == 30000

    # Approved invoices are locked.
    assert client.patch(f"/invoices/{inv['id']}", json={"lines": []}, headers=h["bill"]).status_code == 409


def test_manager_adds_staff_and_sets_calendar(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    r = client.post("/staff", json={"email": "new@a.test".replace(".test", ".example.com"),
                                    "full_name": "Dr New", "role": "doctor",
                                    "password": "long-password-1"}, headers=h["mgr"])
    assert r.status_code == 201
    doc_id = r.json()["id"]
    assert client.post("/staff", json={"email": "x@example.com", "full_name": "X", "role": "doctor",
                                       "password": "long-password-1"}, headers=h["desk"]).status_code == 403

    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).date()
    block = {"weekday": tomorrow.weekday(), "start_time": "08:00", "end_time": "09:00", "slot_minutes": 15}
    assert client.put(f"/staff/{doc_id}/schedule", json=[block], headers=h["mgr"]).status_code == 200
    slots = client.get("/availability", params={"practitioner_id": doc_id, "day": tomorrow.isoformat()},
                       headers=h["desk"]).json()
    assert len(slots) == 4

    # Booking a slot removes it from availability.
    pid = client.post("/patients", json=PATIENT, headers=h["desk"]).json()["patient"]["id"]
    client.post("/appointments", json={"patient_id": pid, "starts_at": slots[0], "practitioner_id": doc_id},
                headers=h["desk"])
    after = client.get("/availability", params={"practitioner_id": doc_id, "day": tomorrow.isoformat()},
                       headers=h["desk"]).json()
    assert len(after) == 3

    client.patch(f"/staff/{doc_id}", json={"is_active": False}, headers=h["mgr"])
    assert all(p["id"] != doc_id for p in client.get("/practitioners", headers=h["desk"]).json())


def test_patient_can_only_book_open_slots_and_sees_statement(client, db_session, practice, monkeypatch):
    h = setup_team(client, db_session, practice)
    from app.models import StaffUser
    doctor = db_session.query(StaffUser).filter_by(email="doc@a.test").one()
    add_all_day_schedule(db_session, practice, doctor)
    me, ph = patient_token(client, practice, monkeypatch, medical_aid_number=None)

    taken = soon(60 * 26)  # not on a slot boundary
    r = client.post("/portal/appointments", json={"starts_at": taken, "practitioner_id": doctor.id},
                    headers=ph)
    assert r.status_code == 409
    day = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
    slot = client.get("/portal/availability", params={"practitioner_id": doctor.id, "day": day},
                      headers=ph).json()[0]
    assert client.post("/portal/appointments", json={"starts_at": slot, "practitioner_id": doctor.id},
                       headers=ph).status_code == 201
    assert client.post("/portal/appointments", json={"starts_at": slot, "practitioner_id": doctor.id},
                       headers=ph).status_code == 409

    # Private patient: invoice estimate is all patient liability; shows on statement once approved.
    inv = client.post("/invoices", json={"patient_id": me["id"], "lines": [
        {"code": "0190", "description": "GP consultation", "unit_cents": 45000}]}, headers=h["bill"]).json()
    assert inv["patient_estimate_cents"] == 45000
    assert client.get("/portal/statement", headers=ph).json()["balance_cents"] == 0
    client.post(f"/invoices/{inv['id']}/approve", headers=h["bill"])
    assert client.get("/portal/statement", headers=ph).json()["balance_cents"] == 45000

    upd = client.patch("/portal/me", headers=ph,
                       json={"medical_aid_scheme": "New Scheme", "mobile_number": "082 000 0001"}).json()
    assert upd["medical_aid_scheme"] == "New Scheme" and upd["mobile_number"] == "+27820000001"


def test_reminders_sent_once(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    booked_patient(client, h)
    db_session.query(OutboundMessage).delete()
    assert send_reminders(db_session) == 1
    assert send_reminders(db_session) == 0
    assert "Reminder" in db_session.query(OutboundMessage).one().body
