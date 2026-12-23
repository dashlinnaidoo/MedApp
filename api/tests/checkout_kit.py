"""Signed visits made through the real API, for everything that happens after a visit."""

import pytest

from app.models import Consultation, Patient, StaffUser

from .conftest import patient_token
from .test_clinical_billing import setup_team, soon

AID = {"medical_aid_scheme": "Bonitas", "medical_aid_number": "B100", "dependant_code": "00"}
RX = {
    "medicine": "Amlodipine 5mg",
    "dose": "1 tablet",
    "route": "Oral",
    "frequency": "Once a day",
    "duration": "30 days",
    "quantity": "30",
    "repeats": 2,
    "instructions": "Take in the morning",
}
VISIT = {
    "diagnoses": [{"code": "I10"}],
    "procedures": [{"code": "0190"}],
    "treatment_plan": "Less salt",
    "prescriptions": [RX],
    "notes": "Staff only note",
    "examination": "Heart sounds normal",
}


@pytest.fixture()
def h(client, db_session, practice, monkeypatch):
    """Sarah (medical aid) with her daughter Lily, Peter who is someone else, and the team."""
    h = setup_team(client, db_session, practice)
    doc = db_session.query(StaffUser).filter_by(email="doc@a.test").one()
    doc.full_name, doc.qualification = "Dr Priya Patel", "MBChB"
    practice.address = "12 Church Street"
    me, h["sarah"] = patient_token(client, practice, monkeypatch, address="1 Oak Road", **AID)
    other, h["peter"] = patient_token(client, practice, monkeypatch, mobile="0820000002", first_name="Peter")
    lily = Patient(
        practice_id=practice.id,
        first_name="Lily",
        last_name="Example",
        date_of_birth=doc_day(2018),
        guardian_patient_id=me["id"],
    )
    db_session.add(lily)
    db_session.commit()
    h.update(sarah_id=me["id"], peter_id=other["id"], lily_id=lily.id, doc_id=doc.id, practice=practice)
    return h


def doc_day(year):
    from datetime import date

    return date(year, 2, 3)


def signed(client, h, patient_id=None, *, who="doc", appointment=True, **fields):
    """Book, see and sign, as staff do. Returns the consultation."""
    pid = patient_id or h["sarah_id"]
    body = {"patient_id": pid}
    if appointment:
        appt = client.post(
            "/appointments", json={"patient_id": pid, "starts_at": soon()}, headers=h["desk"]
        ).json()
        body = {"appointment_id": appt["id"]}
    c = client.post("/consultations", json=body, headers=h[who]).json()
    r = client.patch(f"/consultations/{c['id']}", json={**VISIT, **fields}, headers=h[who])
    assert r.status_code == 200, r.text
    r = client.post(f"/consultations/{c['id']}/sign", headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()


def amend(client, h, c, **fields):
    r = client.patch(
        f"/consultations/{c['id']}", json={**fields, "amendment_reason": "Correction"}, headers=h["doc"]
    )
    assert r.status_code == 200, r.text
    return r.json()


def invoice(client, h, c):
    rows = client.get("/invoices", headers=h["bill"]).json()
    return next(i for i in rows if i["consultation_id"] == c["id"])


def approved(client, h, c):
    inv = invoice(client, h, c)
    r = client.post(f"/invoices/{inv['id']}/approve", headers=h["bill"])
    assert r.status_code == 200, r.text
    return r.json()


def pay(client, h, inv, cents, method="card", **kw):
    r = client.post(
        f"/invoices/{inv['id']}/payments",
        json={"amount_cents": cents, "method": method, **kw},
        headers=h["desk"],
    )
    assert r.status_code == 200, r.text
    return r.json()


def checkout(client, h, c, who="sarah", expect=200):
    r = client.get(f"/portal/visits/{c['id']}/checkout", headers=h[who])
    assert r.status_code == expect, r.text
    return r.json()


def change(db, c, **fields):
    """Set columns that another part of the app fills in."""
    row = db.get(Consultation, c["id"])
    for k, v in fields.items():
        setattr(row, k, v)
    db.commit()
    return row
