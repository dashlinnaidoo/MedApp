"""Problems found by walking a whole visit as the patient, reception, nurse,
doctor and billing, including the slips real people make."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.jobs import send_reminders
from app.models import Appointment, AppointmentStatus, BookingSource, OutboundMessage, Role, Tariff

from .conftest import add_all_day_schedule, login, make_staff, patient_token


@pytest.fixture()
def team(client, db_session, practice):
    people = {"desk": Role.receptionist, "nurse": Role.nurse, "doc": Role.doctor, "bill": Role.billing_admin}
    users = {k: make_staff(db_session, practice, f"{k}@a.test", r) for k, r in people.items()}
    # Medical aid claims need both numbers.
    practice.bhf_practice_number, users["doc"].hpcsa_number = "1234567", "MP0000001"
    db_session.add(Tariff(practice_id=practice.id, code="0190", description="GP consultation",
                          amount_cents=45000))
    db_session.commit()
    return {"users": users, **{k: login(client, f"{k}@a.test") for k in people}}


def register(client, h, first="Thabo", **extra):
    r = client.post("/patients", headers=h, json={
        "first_name": first, "last_name": "Nkosi", "date_of_birth": "1985-11-20", "popia_consent": True,
        **extra})
    assert r.status_code == 201, r.text
    return r.json()["patient"]


def walk_in(client, team, patient):
    return client.post("/appointments", headers=team["desk"], json={
        "patient_id": patient["id"], "starts_at": datetime.now(timezone.utc).isoformat(),
        "practitioner_id": team["users"]["doc"].id, "source": "walk_in"}).json()


def open_visit(client, team, patient, **notes):
    appt = walk_in(client, team, patient)
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=team["doc"]).json()
    if notes:
        r = client.patch(f"/consultations/{c['id']}", json=notes, headers=team["doc"])
        assert r.status_code == 200, r.text
    return appt, c


def signed_visit(client, team, patient, **notes):
    _, c = open_visit(client, team, patient, **notes)
    r = client.post(f"/consultations/{c['id']}/sign", headers=team["doc"])
    assert r.status_code == 200, r.text
    return c


def invoice_for(client, team, c):
    return next((i for i in client.get("/invoices", headers=team["bill"]).json()
                 if i["consultation_id"] == c["id"]), None)


CODE = [{"code": "0190", "description": "GP consultation", "quantity": 1}]


def test_other_screens_hear_about_a_check_in(client, team):
    appt = walk_in(client, team, register(client, team["desk"]))
    token = team["nurse"]["Authorization"].split()[1]
    with client.websocket_connect(f"/ws/queue?token={token}") as ws:
        client.post(f"/appointments/{appt['id']}/call", json={}, headers=team["nurse"])
        assert ws.receive_json() == {"type": "queue.changed", "id": appt["id"], "status": "with_nurse"}


def test_reception_adds_items_when_the_doctor_only_typed_procedures(client, team):
    p = register(client, team["desk"], medical_aid_scheme="Bonitas", medical_aid_number="B1")
    client.post(f"/patients/{p['id']}/medical-aid/verify", json={"verified": True}, headers=team["desk"])
    c = signed_visit(client, team, p, bill_to="medical_aid", procedures_note="Consultation",
                     diagnoses=[{"code": "J06.9"}])
    inv = invoice_for(client, team, c)
    url = f"/invoices/{inv['id']}"
    assert client.post(f"{url}/send-to-medical-aid", headers=team["desk"]).status_code == 422
    assert client.get("/tariffs", headers=team["desk"]).json()[0]["code"] == "0190"

    line = {"code": "0190", "description": "GP consultation", "quantity": 1}
    cheap = client.patch(url, json={"lines": [{**line, "unit_cents": 100}]}, headers=team["desk"])
    assert cheap.status_code == 403
    r = client.patch(url, json={"lines": [{**line, "unit_cents": 45000}]}, headers=team["desk"]).json()
    assert r["total_cents"] == r["medical_aid_estimate_cents"] == 45000

    # A later correction to the notes keeps what reception added.
    client.patch(f"/consultations/{c['id']}", json={"notes": "Typo fixed", "amendment_reason": "Typo"},
                 headers=team["doc"])
    assert invoice_for(client, team, c)["total_cents"] == 45000
    sent = client.post(f"{url}/send-to-medical-aid", headers=team["desk"])
    assert sent.status_code == 200 and sent.json()["claim_status"] == "submitted"


def test_invoice_numbers_never_repeat(client, team):
    p = register(client, team["desk"])
    first = signed_visit(client, team, p, bill_to="private", procedures=CODE)
    second = signed_visit(client, team, p, bill_to="private", procedures=CODE)
    client.patch(f"/consultations/{first['id']}", headers=team["doc"],
                 json={"bill_to": "no_charge", "amendment_reason": "Staff member"})
    assert invoice_for(client, team, first) is None
    third = signed_visit(client, team, p, bill_to="private", procedures=CODE)
    assert invoice_for(client, team, second)["number"] != invoice_for(client, team, third)["number"]


def test_half_paid_claim_is_not_marked_paid(client, team):
    p = register(client, team["desk"], medical_aid_scheme="Bonitas", medical_aid_number="B1")
    c = signed_visit(client, team, p, bill_to="medical_aid", procedures=CODE, diagnoses=[{"code": "J06.9"}])
    url = f"/invoices/{invoice_for(client, team, c)['id']}"
    client.post(f"{url}/approve", headers=team["bill"])

    def pay(cents, ref):
        return client.post(f"{url}/payments", headers=team["bill"], json={
            "amount_cents": cents, "method": "medical_aid", "reference": ref}).json()
    assert pay(23000, "E1")["claim_status"] == "partially_paid"
    assert pay(22000, "E2")["claim_status"] == "paid"


def test_patient_is_not_asked_to_pay_what_the_medical_aid_is_paying(client, team, practice, monkeypatch):
    me, ph = patient_token(client, practice, monkeypatch, medical_aid_scheme="Bonitas",
                           medical_aid_number="B1")
    c = signed_visit(client, team, me, bill_to="medical_aid", procedures=CODE, diagnoses=[{"code": "J06.9"}])
    url = f"/invoices/{invoice_for(client, team, c)['id']}"
    client.post(f"/patients/{me['id']}/medical-aid/verify", json={"verified": True}, headers=team["desk"])
    client.post(f"{url}/send-to-medical-aid", headers=team["desk"])
    st = client.get("/portal/statement", headers=ph).json()
    assert (st["balance_cents"], st["awaiting_medical_aid_cents"]) == (0, 45000)
    # Rejected: it only becomes the patient's once staff say so.
    claim = client.get(f"{url}/claim", headers=team["bill"]).json()["id"]
    client.post(f"/claims/{claim}/response", json={"status": "rejected", "category": "benefits_exhausted"},
                headers=team["bill"])
    st = client.get("/portal/statement", headers=ph).json()
    assert (st["balance_cents"], st["awaiting_medical_aid_cents"]) == (0, 45000)
    client.post(f"/claims/{claim}/settle", json={"outcome": "patient_owes"}, headers=team["bill"])
    st = client.get("/portal/statement", headers=ph).json()
    assert (st["balance_cents"], st["awaiting_medical_aid_cents"]) == (45000, 0)


def test_back_to_the_waiting_room_keeps_the_vitals_step_done(client, team):
    appt = walk_in(client, team, register(client, team["desk"]))
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=team["nurse"]).json()
    client.patch(f"/consultations/{c['id']}", json={"vitals": {"pulse": 70}}, headers=team["nurse"])
    client.post(f"/appointments/{appt['id']}/vitals-done", headers=team["nurse"])
    client.post(f"/appointments/{appt['id']}/call", json={}, headers=team["doc"])
    r = client.patch(f"/appointments/{appt['id']}/status", json={"status": "checked_in"},
                     headers=team["desk"])
    assert r.json()["status"] == "ready_for_doctor"


def test_finished_visit_stays_finished(client, team):
    appt, c = open_visit(client, team, register(client, team["desk"]), bill_to="private")
    client.post(f"/consultations/{c['id']}/sign", headers=team["doc"])
    r = client.patch(f"/appointments/{appt['id']}/status", json={"status": "booked"}, headers=team["desk"])
    assert r.status_code == 409


def test_late_patient_can_still_check_in_with_a_spaced_out_id(client, db_session, practice, team):
    p = register(client, team["desk"], id_number="850101 5800 08 8")
    appt = client.post("/appointments", headers=team["desk"], json={
        "patient_id": p["id"], "starts_at": datetime.now(timezone.utc).isoformat()}).json()
    client.patch(f"/appointments/{appt['id']}/status", json={"status": "no_show"}, headers=team["desk"])
    r = client.post("/checkin", json={"practice_id": practice.id, "id_number": "8501015800 088",
                                      "date_of_birth": "1985-11-20"})
    assert r.status_code == 200, r.text


def test_patient_hears_when_reception_cancels_but_not_when_moving(client, db_session, team):
    p = register(client, team["desk"], mobile_number="0820000003")

    def cancel(reason):
        soon = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        a = client.post("/appointments", json={"patient_id": p["id"], "starts_at": soon},
                        headers=team["desk"]).json()
        client.patch(f"/appointments/{a['id']}/status", json={"status": "cancelled", "reason": reason},
                     headers=team["desk"])
        return [m.body for m in db_session.query(OutboundMessage) if "cancelled" in m.body]
    assert cancel("Rescheduled") == []
    assert len(cancel("Doctor unavailable")) == 1


@pytest.mark.parametrize("q", ["082 000 0003", "0820000003", "+27 82 000 0003", "Nkosi Thabo", "thabo  nk"])
def test_reception_finds_a_patient_however_they_type_it(client, team, q):
    register(client, team["desk"], mobile_number="0820000003")
    assert len(client.get("/patients", params={"q": q}, headers=team["desk"]).json()) == 1


@pytest.mark.parametrize("bad, says", [
    ({"date_of_birth": "2090-01-01"}, "Date of birth can't be in the future."),
    ({"first_name": "   "}, "First name is required."),
    ({"mobile_number": "12"}, "The cellphone number doesn't look right."),
])
def test_registration_slips_get_a_plain_message(client, team, bad, says):
    r = client.post("/patients", headers=team["desk"], json={
        "first_name": "A", "last_name": "B", "date_of_birth": "1990-01-01", **bad})
    assert r.status_code == 422 and r.json()["detail"].startswith(says)


def test_swapped_blood_pressure_and_decimal_pulse(client, team):
    _, c = open_visit(client, team, register(client, team["desk"]))

    def detail(vitals):
        r = client.patch(f"/consultations/{c['id']}", json={"vitals": vitals}, headers=team["nurse"])
        return r.status_code, r.json()["detail"]
    assert detail({"bp_systolic": 80, "bp_diastolic": 120}) == (
        422, "BP diastolic must be lower than BP systolic. Were the two swapped?")
    assert detail({"pulse": 72.5}) == (422, "Pulse must be a whole number.")


def test_medicine_lines_left_empty(client, team):
    p = register(client, team["desk"])
    _, c = open_visit(client, team, p, bill_to="private",
                      prescriptions=[{"medicine": "", "dose": "1 tablet"}, {"medicine": "", "route": "Oral"}])
    r = client.post(f"/consultations/{c['id']}/sign", headers=team["doc"])
    assert r.status_code == 422 and "no name" in r.json()["detail"]
    client.patch(f"/consultations/{c['id']}", headers=team["doc"],
                 json={"prescriptions": [{"medicine": "Panado"}, {"medicine": "", "route": "Oral"}]})
    r = client.post(f"/consultations/{c['id']}/sign", headers=team["doc"]).json()
    assert [x["medicine"] for x in r["prescriptions"]] == ["Panado"]


def test_patient_cannot_lose_or_take_a_sign_in_number(client, team, practice, monkeypatch):
    register(client, team["desk"], mobile_number="0820000003")
    _, ph = patient_token(client, practice, monkeypatch)
    assert client.patch("/portal/me", json={"mobile_number": None}, headers=ph).status_code == 422
    assert client.patch("/portal/me", json={"mobile_number": "082 000 0003"}, headers=ph).status_code == 409
    assert client.patch("/portal/me", json={"mobile_number": "082 000 0001"}, headers=ph).status_code == 200


def test_same_slot_twice(client, db_session, practice, team, monkeypatch):
    add_all_day_schedule(db_session, practice, team["users"]["doc"])
    _, ph = patient_token(client, practice, monkeypatch)
    day = (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat()
    doc = team["users"]["doc"].id
    slot = client.get(f"/portal/availability?practitioner_id={doc}&day={day}", headers=ph).json()[0]
    codes = [client.post("/portal/appointments", json={"starts_at": slot, "practitioner_id": doc},
                         headers=ph).status_code for _ in range(2)]
    assert codes == [201, 409]


def test_reminder_says_today_or_tomorrow(client, db_session, team, practice):
    p = register(client, team["desk"], mobile_number="0820000003")
    now = datetime(2026, 12, 22, 7, 0, tzinfo=ZoneInfo("Africa/Johannesburg"))
    for hours in (3, 23.5):
        db_session.add(Appointment(practice_id=practice.id, patient_id=p["id"], reference=f"R{hours}",
                                   starts_at=now + timedelta(hours=hours),
                                   status=AppointmentStatus.booked, source=BookingSource.reception))
    db_session.commit()
    send_reminders(db_session, now)
    bodies = sorted(m.body[:40] for m in db_session.query(OutboundMessage) if "Reminder" in m.body)
    assert ["today" in b for b in bodies] == [True, False]
