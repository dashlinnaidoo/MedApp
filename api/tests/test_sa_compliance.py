"""South African document and claim rules: Medicines Act reg 33 (prescriptions),
HPCSA rule 16 (medical certificates) and Medical Schemes Act regs 5 and 6 (claims)."""
from datetime import date

from .test_clinical_billing import booked_patient, setup_team


def test_manager_sets_practice_details_printed_on_documents(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    body = {"name": "Jacaranda Family Practice", "bhf_practice_number": "0123456",
            "address": "12 Church St, Pretoria, 0002", "phone": "012 345 6789",
            "email": "rooms@example.test", "vat_number": "4123456789"}
    assert client.put("/practice", json=body, headers=h["desk"]).status_code == 403
    r = client.put("/practice", json=body, headers=h["mgr"])
    assert r.status_code == 200
    got = client.get("/practice", headers=h["doc"]).json()
    for k, v in body.items():
        assert got[k] == v


def test_staff_carry_hpcsa_number_and_qualification(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    staff = client.get("/staff", headers=h["mgr"]).json()
    doc = next(s for s in staff if s["email"] == "doc@a.test")
    r = client.patch(f"/staff/{doc['id']}", json={"hpcsa_number": "MP0123456",
                                                  "qualification": "MBChB (UCT)"}, headers=h["mgr"])
    assert r.status_code == 200
    assert r.json()["hpcsa_number"] == "MP0123456"
    me = client.get("/auth/me", headers=h["doc"]).json()
    assert me["hpcsa_number"] == "MP0123456" and me["qualification"] == "MBChB (UCT)"


def test_consultation_shows_prescriber_details_and_sick_note_fitness(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    staff = client.get("/staff", headers=h["mgr"]).json()
    doc = next(s for s in staff if s["email"] == "doc@a.test")
    client.patch(f"/staff/{doc['id']}", json={"hpcsa_number": "MP0123456", "qualification": "MBChB"},
                 headers=h["mgr"])
    _, appt = booked_patient(client, h)
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["doc"]).json()
    assert c["sick_note_fitness"] == "unfit" and c["sick_note_show_diagnosis"] is False
    r = client.patch(f"/consultations/{c['id']}", json={
        "diagnoses": [{"code": "J06.9"}], "sick_note_days": 2,
        "sick_note_fitness": "light_duty", "sick_note_show_diagnosis": True}, headers=h["doc"])
    assert r.status_code == 200
    out = r.json()
    assert out["sick_note_fitness"] == "light_duty" and out["sick_note_show_diagnosis"] is True
    assert out["practitioner_hpcsa_number"] == "MP0123456"
    assert out["practitioner_qualification"] == "MBChB"
    assert client.patch(f"/consultations/{c['id']}", json={"sick_note_fitness": "maybe"},
                        headers=h["doc"]).status_code == 422


def test_invoice_shows_medical_aid_claim_deadline(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["doc"]).json()
    client.patch(f"/consultations/{c['id']}", json={"diagnoses": [{"code": "I10"}],
                                                    "procedures": [{"code": "0190"}]}, headers=h["doc"])
    client.post(f"/consultations/{c['id']}/sign", headers=h["doc"])
    inv = client.get("/invoices", headers=h["bill"]).json()[0]
    served = date.fromisoformat(inv["service_date"])
    deadline = date.fromisoformat(inv["claim_deadline"])
    months = (deadline.year - served.year) * 12 + deadline.month - served.month
    assert months == 4
