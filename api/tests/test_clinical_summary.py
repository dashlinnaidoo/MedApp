"""The patient's story beside the notes: visits, medicines, results, documents and benefits."""

from datetime import date, datetime, timedelta, timezone

import pytest

from app.clinical_summary import lasts_until
from app.models import (
    AuditLog,
    BenefitCheck,
    Consultation,
    ConsultationStatus,
    Patient,
    PatientResult,
    ResultKind,
    StaffUser,
)

from .conftest import login, make_practice, make_staff
from .test_clinical_billing import setup_team

NOW = datetime.now(timezone.utc)
DAY = date(2026, 1, 31)


@pytest.mark.parametrize("rx, until", [
    ({"duration": "5 days"}, date(2026, 2, 5)),
    ({"duration": "1 month"}, date(2026, 2, 28)),
    ({"duration": "1 month", "repeats": 2}, date(2026, 4, 30)),
    ({"duration": "6 months (chronic)"}, date(2026, 7, 31)),
    ({"duration": "", "instructions": "3 months"}, date(2026, 4, 30)),  # how older scripts were written
    ({"duration": "Until finished"}, None),
    ({"duration": "", "instructions": "Take with food for 2 days if sore"}, None),
    ({"frequency": "Immediately, once (stat)"}, DAY),
])
def test_how_long_a_medicine_lasts(rx, until):
    assert lasts_until(rx, DAY) == until


@pytest.fixture()
def team(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    p = Patient(practice_id=practice.id, first_name="Joseph", last_name="M", date_of_birth=date(1950, 1, 1),
                allergies=["Penicillin"], chronic_conditions=["Asthma"], medical_aid_scheme="Bonitas")
    db_session.add(p)
    db_session.commit()
    h["patient"], h["doctor"] = p, db_session.query(StaffUser).filter_by(email="doc@a.test").one()
    return h


def visit(db, h, days_ago, rx=(), status=ConsultationStatus.signed, code="I10"):
    when = NOW - timedelta(days=days_ago)
    c = Consultation(practice_id=h["patient"].practice_id, patient_id=h["patient"].id, status=status,
                     practitioner_id=h["doctor"].id, created_at=when, prescriptions=list(rx),
                     signed_at=when if status == ConsultationStatus.signed else None,
                     diagnoses=[{"code": code, "description": code}])
    db.add(c)
    db.commit()
    return c


def summary(client, h, who="doc"):
    return client.get(f"/patients/{h['patient'].id}/clinical-summary", headers=h[who])


def test_the_last_five_visits_and_the_medicines(client, db_session, team):
    old = visit(db_session, team, 400, [{"medicine": "Amlodipine 5mg", "duration": "1 month"},
                                        {"medicine": "Ibuprofen 200mg", "duration": "5 days"}])
    for days in (90, 80, 70, 60):
        visit(db_session, team, days, [])
    visit(db_session, team, 10, [{"medicine": "amlodipine  5MG", "duration": "1 month", "dose": "2 tablets"},
                                 {"medicine": "Salbutamol", "duration": "Until finished"}])
    visit(db_session, team, 0, [{"medicine": "Not signed yet"}], status=ConsultationStatus.draft)
    r = summary(client, team)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["visits"]) == 5 and old.id not in [v["consultation_id"] for v in body["visits"]]
    assert body["visits"][0]["diagnoses"] == [{"code": "I10", "description": "I10"}]
    state = {m["prescription"]["medicine"]: m["state"] for m in body["medicines"]}
    # The newest script for a medicine counts, and one without a clear length is never called finished.
    assert state == {"amlodipine  5MG": "current", "Salbutamol": "unknown", "Ibuprofen 200mg": "past"}
    assert body["medicines"][0]["prescription"]["dose"] == "2 tablets"
    assert body["allergies"] == ["Penicillin"] and body["chronic_conditions"] == ["Asthma"]
    assert db_session.query(AuditLog).filter_by(entity="clinical_summary", action="view").count() == 1


def test_results_documents_and_benefits(client, db_session, team):
    p = team["patient"]
    for n in range(7):
        db_session.add(PatientResult(
            practice_id=p.practice_id, patient_id=p.id, kind=ResultKind.lab, panel=f"Panel {n}",
            taken_on=date(2026, 1, 1) + timedelta(days=n), finding="abnormal", entered_by="x",
            values=[{"code": "k", "name": "Potassium", "value": 5.9, "unit": "mmol/L", "low": 3.5,
                     "high": 5.1, "flag": "H"}]))
    db_session.add(BenefitCheck(practice_id=p.practice_id, patient_id=p.id, membership_status="active",
                                benefits="Three GP visits left"))
    db_session.commit()
    client.post(f"/patients/{p.id}/documents", headers=team["desk"], json={
        "kind": "sick_note", "title": "From Dr X", "data_base64": "iVBORw0KGgoAAAA="})
    body = summary(client, team, "nurse").json()
    assert [r["title"] for r in body["results"]] == [f"Panel {n}" for n in (6, 5, 4, 3, 2)]
    assert body["results"][0]["values"][0]["flag"] == "H" and body["results"][0]["reviewed_at"] is None
    assert body["documents"][0]["title"] == "From Dr X"
    assert body["benefits"]["benefits"] == "Three GP visits left"


def test_only_this_practices_clinicians_may_read_it(client, db_session, team):
    assert [summary(client, team, who).status_code for who in ("desk", "bill", "mgr")] == [403] * 3
    from app.models import Role
    make_staff(db_session, make_practice(db_session, "B"), "doc@b.test", Role.doctor)
    team["other"] = login(client, "doc@b.test")
    assert summary(client, team, "other").status_code == 404
