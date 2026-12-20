"""Rejected forms say what's wrong in plain words, never a bare "422"."""

from .test_clinical_billing import booked_patient, setup_team


def test_out_of_range_vitals_say_which_field_and_the_allowed_range(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["nurse"]).json()
    r = client.patch(f"/consultations/{c['id']}", headers=h["nurse"],
                     json={"vitals": {"bp_systolic": 2, "bp_diastolic": 2, "pulse": 60}})
    assert r.status_code == 422
    body = r.json()
    assert isinstance(body["detail"], str)
    assert "BP systolic must be between 40 and 300" in body["detail"]
    assert "BP diastolic must be between 20 and 200" in body["detail"]
    assert {e["field"] for e in body["errors"]} == {"bp_systolic", "bp_diastolic"}


def test_other_forms_get_plain_messages_too(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    r = client.post("/patients", headers=h["desk"], json={"first_name": "", "last_name": "X",
                                                          "date_of_birth": "not a date"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert "First name" in r.json()["detail"] and "Date of birth" in r.json()["detail"]
