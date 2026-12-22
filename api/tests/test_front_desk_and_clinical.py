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

    _, appt2 = booked_patient(client, h, first_name="Second", mobile_number="0825550001")
    c = client.post("/consultations", json={"appointment_id": appt2["id"]}, headers=h["doc"]).json()
    client.patch(f"/consultations/{c['id']}", json={"diagnoses": [{"code": "I10"}],
                                                    "procedures": [{"code": "0190"}]}, headers=h["doc"])
    client.post(f"/consultations/{c['id']}/sign", headers=h["doc"])
    inv = client.get("/invoices", params={"status": "draft"}, headers=h["bill"]).json()[0]
    client.post(f"/invoices/{inv['id']}/approve", headers=h["doc"])
    pid = inv["patient_id"]
    client.post(f"/patients/{pid}/medical-aid/verify", json={"verified": True}, headers=h["desk"])
    client.post(f"/invoices/{inv['id']}/send-to-medical-aid", headers=h["desk"])
    claim = client.get(f"/invoices/{inv['id']}/claim", headers=h["bill"]).json()
    client.post(f"/claims/{claim['id']}/response", headers=h["bill"],
                json={"status": "rejected", "category": "benefits_exhausted"})
    out = client.get(f"/invoices/{inv['id']}", headers=h["bill"]).json()
    assert out["claim_status"] == "rejected" and out["claim_note"] == "Benefits used up"


def test_website_on_another_device_on_the_wifi_is_allowed(client):
    for origin, ok in [("http://192.168.110.250:3000", True), ("http://10.0.0.5:3001", True),
                       ("http://172.20.1.9:3000", True), ("https://evil.example.com", False),
                       ("http://192.168.1.1.evil.com", False)]:
        r = client.options("/health", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
        assert (r.headers.get("access-control-allow-origin") == origin) is ok, origin


def test_old_sqlite_demo_database_gets_new_columns(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, inspect, text

    from app import db as dbmod
    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as c:  # a patients table from before the "sex" column existed
        c.execute(text("CREATE TABLE patients (id VARCHAR(36) PRIMARY KEY, first_name VARCHAR(100))"))
    monkeypatch.setattr(dbmod, "engine", eng)
    dbmod.prepare_sqlite()
    cols = {c["name"] for c in inspect(eng).get_columns("patients")}
    assert {"sex", "medical_aid_scheme"} <= cols
    assert inspect(eng).has_table("patient_results")
