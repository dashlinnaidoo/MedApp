from .test_clinical_billing import PATIENT, booked_patient, setup_team


def test_duplicate_check_before_registering(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid = client.post("/patients", json=PATIENT, headers=h["desk"]).json()["patient"]["id"]
    by_id = client.get("/patients/duplicates", params={"id_number": PATIENT["id_number"]},
                       headers=h["desk"]).json()
    assert [p["id"] for p in by_id] == [pid]
    by_name = client.get("/patients/duplicates", headers=h["desk"],
                         params={"first_name": "joseph", "last_name": "SAMPLE",
                                 "date_of_birth": PATIENT["date_of_birth"]}).json()
    assert [p["id"] for p in by_name] == [pid]
    assert client.get("/patients/duplicates", params={"first_name": "Joseph"},
                      headers=h["desk"]).json() == []


def test_sick_note_start_date_and_structured_prescription(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["doc"]).json()
    r = client.patch(f"/consultations/{c['id']}", headers=h["doc"], json={
        "sick_note_days": 3, "sick_note_from": "2026-12-18", "diagnoses": [{"code": "I10"}],
        "prescriptions": [{"medicine": "Amoxicillin 500mg", "dose": "1 capsule", "route": "Oral",
                           "frequency": "Three times a day (tds)", "duration": "7 days",
                           "quantity": "21", "repeats": 0}],
    })
    assert r.status_code == 200, r.text
    assert r.json()["sick_note_from"] == "2026-12-18"
    assert r.json()["prescriptions"][0]["frequency"] == "Three times a day (tds)"
    signed = client.post(f"/consultations/{c['id']}/sign", headers=h["doc"]).json()
    assert signed["sick_note_from"] == "2026-12-18"


def test_cancel_reason_and_claim_rejection_reason(client, db_session, practice):
    from app.models import AuditLog
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    r = client.patch(f"/appointments/{appt['id']}/status", headers=h["desk"],
                     json={"status": "cancelled", "reason": "Patient cancelled"})
    assert r.status_code == 200
    log = db_session.query(AuditLog).filter_by(action="status", entity_id=appt["id"]).one()
    assert log.detail["reason"] == "Patient cancelled"

    _, appt2 = booked_patient(client, h)
    c = client.post("/consultations", json={"appointment_id": appt2["id"]}, headers=h["doc"]).json()
    client.patch(f"/consultations/{c['id']}", json={"diagnoses": [{"code": "I10"}],
                                                    "procedures": [{"code": "0190"}]}, headers=h["doc"])
    client.post(f"/consultations/{c['id']}/sign", headers=h["doc"])
    inv = client.get("/invoices", params={"status": "draft"}, headers=h["bill"]).json()[0]
    client.post(f"/invoices/{inv['id']}/approve", headers=h["doc"])
    out = client.post(f"/invoices/{inv['id']}/claim-status", headers=h["bill"],
                      json={"claim_status": "rejected", "note": "Benefits exhausted"}).json()
    assert out["claim_status"] == "rejected" and out["claim_note"] == "Benefits exhausted"
