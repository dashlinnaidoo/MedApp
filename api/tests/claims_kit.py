"""A signed visit that is ready to be claimed, for the claims tests."""

from datetime import date, datetime, timedelta, timezone

from app.billing import account_holder, draft_from_consultation
from app.claims import local_day
from app.models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Consultation,
    ConsultationStatus,
    Invoice,
    Patient,
    StaffUser,
    Task,
)
from app.services import new_reference

from .test_clinical_billing import setup_team

NOW = datetime.now(timezone.utc)
AID = {
    "medical_aid_scheme": "Bonitas",
    "medical_aid_number": "B100",
    "dependant_code": "00",
    "medical_aid_verified_at": NOW,
}


def make_patient(db, practice, **kw):
    p = Patient(
        **{
            "practice_id": practice.id,
            "first_name": "Sarah",
            "last_name": "Naidoo",
            "date_of_birth": date(1990, 4, 12),
            **AID,
            **kw,
        }
    )
    db.add(p)
    db.commit()
    return p


def visit(
    db, practice, patient=None, *, codes=("0190",), diagnoses=("I10",), days_ago=0, bill_to="medical_aid"
):
    """A visit the doctor signed. Returns its draft invoice."""
    patient = patient or make_patient(db, practice)
    doctor = db.query(StaffUser).filter_by(practice_id=practice.id, email="doc@a.test").one()
    when = NOW - timedelta(days=days_ago)
    appt = Appointment(
        practice_id=practice.id,
        patient_id=patient.id,
        practitioner_id=doctor.id,
        starts_at=when,
        status=AppointmentStatus.completed,
        source=BookingSource.reception,
        reference=new_reference(),
    )
    db.add(appt)
    db.flush()
    c = Consultation(
        practice_id=practice.id,
        patient_id=patient.id,
        practitioner_id=doctor.id,
        appointment_id=appt.id,
        status=ConsultationStatus.signed,
        signed_at=when,
        created_at=when,
        bill_to=bill_to,
        diagnoses=[{"code": d, "description": ""} for d in diagnoses],
        procedures=[{"code": x, "quantity": 1} for x in codes],
    )
    db.add(c)
    db.flush()
    inv = draft_from_consultation(db, c)
    inv.created_at = when
    db.commit()
    assert inv.account_holder_id == account_holder(db, patient).id
    return inv


def team(client, db, practice):
    return setup_team(client, db, practice)


def claim_of(client, h, inv, who="bill"):
    r = client.get(f"/invoices/{inv.id}/claim", headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()


def post(client, h, path, body=None, who="bill", expect=200):
    r = client.post(path, json=body or {}, headers=h[who])
    assert r.status_code == expect, r.text
    return r.json()


def sent(client, h, inv, **body):
    """The claim for this invoice, marked as sent."""
    c = claim_of(client, h, inv)
    return post(client, h, f"/claims/{c['id']}/sent", {"via": "website", "reference": "S-1", **body})


def answer(client, h, claim, status, expect=200, **body):
    return post(client, h, f"/claims/{claim['id']}/response", {"status": status, **body}, expect=expect)


def pay(client, h, claim, cents, reference="EFT-1", expect=200, **item):
    return post(
        client,
        h,
        "/claims/remittance",
        {
            "scheme": "Bonitas",
            "reference": reference,
            "paid_on": local_day().isoformat(),
            "items": [{"claim_id": claim["id"], "paid_cents": cents, **item}],
        },
        expect=expect,
    )


def tasks(db, key, status="open"):
    db.expire_all()
    return db.query(Task).filter_by(dedupe_key=key, status=status).all()


def fresh(db, inv) -> Invoice:
    db.expire_all()
    return db.get(Invoice, inv.id)
