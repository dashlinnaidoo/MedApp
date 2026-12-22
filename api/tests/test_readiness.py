# ruff: noqa: F811
"""What is still missing before a visit, and the task that chases it."""

import sys
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models import (
    Appointment,
    AppointmentStatus,
    BenefitCheck,
    BookingSource,
    DocumentKind,
    Patient,
    PatientDocument,
    PracticeForm,
    SchemeRule,
    Tariff,
    Task,
    VisitType,
)
from app.prepare import for_visit
from app.readiness import readiness, run
from app.tasks import sweep_tasks

from .conftest import make_practice
from .test_booking import DAY, at, morning, team  # noqa: F401

NOW = at(8) - timedelta(days=2)


@pytest.fixture()
def no_claims(monkeypatch):
    """Section 3 isn't installed."""
    monkeypatch.setitem(sys.modules, "app.claims", None)


@pytest.fixture()
def claims(monkeypatch):
    """Section 3's module, with what it would answer."""
    fake = SimpleNamespace(check=None, split=None)
    fake.latest_benefit_check = lambda db, patient_id: fake.check
    fake.estimate = lambda db, patient, cents: fake.split
    monkeypatch.setitem(sys.modules, "app.claims", fake)
    return fake


@pytest.fixture()
def visit(db_session, practice, team, no_claims):
    """A member's booking with nothing done yet."""
    p = db_session.get(Patient, team["sarah_id"])
    p.medical_aid_scheme, p.medical_aid_number, p.popia_consent_at = "Demo Health", "M1", None
    db_session.query(Tariff).one().amount_cents = 45000
    db_session.add(VisitType(practice_id=practice.id, name="Check-up", tariff_code="0190"))
    db_session.add(
        PracticeForm(
            practice_id=practice.id,
            title="Health",
            questions=[{"id": "q", "label": "Smoke?", "type": "yes_no", "required": True, "options": []}],
        )
    )
    a = Appointment(
        practice_id=practice.id,
        patient_id=p.id,
        practitioner_id=team["doc_id"],
        starts_at=at(8),
        reference="ABCDEF",
        source=BookingSource.patient_app,
        consultation_type="Check-up",
    )
    db_session.add(a)
    db_session.commit()
    return a


def states(db, appt):
    return {i.key: i.state for i in readiness(db, appt).items}


def item(db, appt, key):
    return next(i for i in readiness(db, appt).items if i.key == key)


def check(appt, **kw):
    return BenefitCheck(
        **{
            "practice_id": appt.practice_id,
            "patient_id": appt.patient_id,
            "membership_status": "active",
            "authorisation_required": False,
            "checked_at": appt.starts_at - timedelta(days=3),
            **kw,
        }
    )


def tick_everything(db, appt, claims_module):
    p, prep = appt.patient, for_visit(db, appt)
    p.medical_aid_verified_at = p.popia_consent_at = prep.details_confirmed_at = datetime.now(timezone.utc)
    p.dependant_code = "00"
    db.query(PracticeForm).delete()
    prep.cost_shown, prep.cost_accepted_at = {"fee_cents": 45000}, datetime.now(timezone.utc)
    claims_module.check = check(appt)
    claims_module.split = SimpleNamespace(aid_cents=40000, patient_cents=5000, basis="checked")
    db.commit()


def test_nothing_done_yet(db_session, visit):
    r = readiness(db_session, visit)
    assert r.ready is False
    assert {i.key: i.state for i in r.items} == {
        "details": "missing",
        "membership": "missing",
        "valid_until": "not_needed",
        "dependant_code": "missing",
        "benefits": "missing",
        "forms": "missing",
        "consent": "missing",
        "cost": "missing",
        "documents": "not_needed",
    }
    assert all(i.label and i.detail for i in r.items)
    assert item(db_session, visit, "membership").fix_link == f"/patients/{visit.patient_id}#medical-aid"
    assert item(db_session, visit, "forms").fix_link == f"/getting-ready/{visit.id}"


def test_everything_done(db_session, visit, claims):
    tick_everything(db_session, visit, claims)
    r = readiness(db_session, visit)
    assert r.ready is True, r.items
    assert set(states(db_session, visit).values()) == {"done", "not_needed"}


def test_a_private_patient_needs_nothing_from_a_medical_aid(db_session, visit):
    p = visit.patient
    p.medical_aid_scheme = p.medical_aid_number = None
    s = states(db_session, visit)
    assert {s[k] for k in ("membership", "valid_until", "dependant_code", "benefits", "documents")} == {
        "not_needed"
    }
    # A scheme without a number isn't private.
    p.medical_aid_scheme = "Demo Health"
    assert states(db_session, visit)["membership"] == "missing"


@pytest.mark.parametrize(
    "ends, state, says",
    [
        (DAY - timedelta(days=1), "attention", "before the visit"),
        (DAY, "attention", "soon"),
        (DAY + timedelta(days=30), "attention", "soon"),
        (DAY + timedelta(days=31), "done", ""),
    ],
)
def test_when_the_membership_runs_out(db_session, visit, claims, ends, state, says):
    tick_everything(db_session, visit, claims)
    visit.patient.medical_aid_valid_until = ends
    i = item(db_session, visit, "valid_until")
    assert i.state == state and says in i.detail
    assert readiness(db_session, visit).ready is (state == "done")


@pytest.mark.parametrize(
    "found, membership, benefits",
    [
        ({"membership_status": "suspended"}, "attention", "done"),
        ({"membership_status": "ended"}, "attention", "done"),
        ({"membership_status": "unknown"}, "done", "attention"),
        ({"authorisation_required": True}, "done", "attention"),
        ({"authorisation_required": True, "authorisation_number": "A1"}, "done", "done"),
        ({"checked_at": at(8) - timedelta(days=31)}, "done", "attention"),
    ],
)
def test_what_the_last_benefit_check_said(db_session, visit, claims, found, membership, benefits):
    tick_everything(db_session, visit, claims)
    claims.check = check(visit, **found)
    s = states(db_session, visit)
    assert (s["membership"], s["benefits"]) == (membership, benefits)


def test_the_price(client, db_session, visit, claims, team):
    tick_everything(db_session, visit, claims)
    prep = for_visit(db_session, visit)
    prep.cost_shown = {"fee_cents": 40000}
    i = item(db_session, visit, "cost")
    assert i.state == "attention" and "price changed" in i.detail
    seen = client.get(f"/appointments/{visit.id}/prep", headers=team["desk"]).json()["cost"]
    assert (seen["fee_cents"], seen["aid_cents"], seen["patient_cents"], seen["basis"]) == (
        45000,
        40000,
        5000,
        "checked",
    )
    visit.consultation_type = "Something else"
    assert states(db_session, visit)["cost"] == "not_needed"


def test_documents_the_scheme_asks_for(db_session, visit, claims):
    tick_everything(db_session, visit, claims)
    db_session.add(
        SchemeRule(
            practice_id=visit.practice_id,
            scheme="demo health",
            required_documents=["medical_aid_card", "Referral letter"],
        )
    )
    db_session.commit()

    def scan(kind, title=""):
        d = PatientDocument(
            practice_id=visit.practice_id,
            patient_id=visit.patient_id,
            kind=kind,
            title=title,
            content_type="image/jpeg",
            size_bytes=1,
            content=b"x",
            uploaded_by="x",
        )
        db_session.add(d)
        db_session.commit()
        return d

    i = item(db_session, visit, "documents")
    assert i.state == "missing" and "Medical aid card" in i.detail and "Referral letter" in i.detail
    scan(DocumentKind.medical_aid_card)
    assert item(db_session, visit, "documents").detail == "Still needed: Referral letter"
    d = scan(DocumentKind.prescription, "referral letter from Dr M")
    assert states(db_session, visit)["documents"] == "done"
    d.removed_at = datetime.now(timezone.utc)
    db_session.commit()
    assert states(db_session, visit)["documents"] == "missing"


# --- the task --------------------------------------------------------------------


def ready_tasks(db):
    db.expire_all()
    return db.query(Task).filter(Task.dedupe_key.startswith("visit_ready:")).order_by(Task.created_at).all()


def test_the_task_opens_once_is_kept_up_to_date_and_closes(
    client, db_session, visit, team, monkeypatch, claims
):
    assert run(db_session, at(8) - timedelta(days=4)) == 0
    assert run(db_session, NOW) == 1 and run(db_session, NOW) == 0
    (t,) = ready_tasks(db_session)
    assert (t.dedupe_key, t.kind, t.assigned_role) == (
        f"visit_ready:{visit.id}",
        "prepare_visit",
        "receptionist",
    )
    assert "Cost" in t.detail and "Privacy consent" in t.detail and t.due_at == at(8)
    # What the patient finishes disappears from the task there and then.
    client.post(
        f"/portal/appointments/{visit.id}/prep/cost", json={"fee_cents": 45000}, headers=team["sarah"]
    )
    (t,) = ready_tasks(db_session)
    assert "Cost" not in t.detail and t.status == "open"
    tick_everything(db_session, visit, claims)
    assert run(db_session, NOW) == 1
    (t,) = ready_tasks(db_session)
    assert t.status == "done" and "ready" in t.outcome
    assert run(db_session, NOW) == 0


def test_checking_the_medical_aid_can_finish_it(client, db_session, visit, team, claims):
    tick_everything(db_session, visit, claims)
    visit.patient.medical_aid_verified_at = None
    db_session.commit()
    run(db_session, NOW)
    client.post(
        f"/patients/{visit.patient_id}/medical-aid/verify", json={"verified": True}, headers=team["desk"]
    )
    assert ready_tasks(db_session)[0].status == "done"


def test_cancelled_moved_dismissed_and_finished_visits(client, db_session, visit, team):
    run(db_session, NOW)
    client.post(
        f"/portal/appointments/{visit.id}/move",
        json={"starts_at": at(8, 15).isoformat()},
        headers=team["sarah"],
    )
    assert ready_tasks(db_session)[0].status == "done"
    assert run(db_session, NOW) == 1  # for the new time
    t = ready_tasks(db_session)[1]
    client.post(f"/tasks/{t.id}/cancel", json={"outcome": "Phoned her"}, headers=team["desk"])
    assert run(db_session, NOW) == 0
    db_session.delete(ready_tasks(db_session)[1])
    db_session.commit()
    run(db_session, NOW)
    visit.status = AppointmentStatus.completed
    db_session.commit()
    run(db_session, NOW)
    assert "open" not in [t.status for t in ready_tasks(db_session)]


def test_it_replaces_the_medical_aid_task(db_session, visit):
    def kinds():
        db_session.expire_all()
        return sorted(t.kind for t in db_session.query(Task).filter_by(status="open"))

    sweep_tasks(db_session, at(8) - timedelta(days=5))
    run(db_session, at(8) - timedelta(days=5))
    assert kinds() == ["verify_aid"]
    sweep_tasks(db_session, NOW)
    run(db_session, NOW)
    assert kinds() == ["prepare_visit"]


def test_the_list_for_reception(client, db_session, visit, team):
    visit.starts_at = datetime.now(timezone.utc) + timedelta(days=1)
    b = make_practice(db_session, "B")
    other = Patient(practice_id=b.id, first_name="X", last_name="Y", date_of_birth=date(1980, 1, 1))
    db_session.add(other)
    db_session.flush()
    theirs = Appointment(
        practice_id=b.id,
        patient_id=other.id,
        starts_at=visit.starts_at,
        reference="BBBBBB",
        source=BookingSource.reception,
    )
    db_session.add(theirs)
    db_session.commit()
    (row,) = client.get("/getting-ready", headers=team["desk"]).json()
    assert row["appointment"]["id"] == visit.id and row["ready"] is False and len(row["items"]) == 9
    assert client.get(f"/appointments/{visit.id}/readiness", headers=team["desk"]).json()["ready"] is False
    assert client.get(f"/appointments/{theirs.id}/readiness", headers=team["desk"]).status_code == 404
    assert client.get("/getting-ready", headers=team["sarah"]).status_code == 401


def test_a_walk_in_only_needs_the_medical_aid_checked(client, db_session, visit, team):
    visit.source, visit.status = BookingSource.walk_in, AppointmentStatus.checked_in
    visit.starts_at = datetime.now(timezone.utc)
    db_session.commit()
    (row,) = client.get("/getting-ready", headers=team["desk"]).json()
    assert [i["key"] for i in row["items"]] == ["membership"]
    assert run(db_session) == 0
    assert sweep_tasks(db_session) == 1
    visit.patient.medical_aid_verified_at = datetime.now(timezone.utc)
    db_session.commit()
    assert client.get("/getting-ready", headers=team["desk"]).json() == []


# --- what each scheme asks for -----------------------------------------------------


def test_scheme_rules(client, db_session, team):
    rule = {
        "scheme": " Demo Health ",
        "required_documents": ["medical_aid_card", " Referral letter ", ""],
        "how_to_claim": "On their website",
        "authorisation_note": "Phone first for scans",
    }
    assert client.put("/scheme-rules", json=rule, headers=team["desk"]).status_code == 403
    r = client.put("/scheme-rules", json=rule, headers=team["mgr"])
    assert r.status_code == 200 and r.json()["required_documents"] == ["medical_aid_card", "Referral letter"]
    client.put(
        "/scheme-rules", json={"scheme": "demo health", "how_to_claim": "By email"}, headers=team["mgr"]
    )
    for who in ("desk", "bill"):
        (seen,) = client.get("/scheme-rules", headers=team[who]).json()
    assert seen["how_to_claim"] == "By email" and seen["required_documents"] == []
    theirs = SchemeRule(practice_id=make_practice(db_session, "B").id, scheme="Theirs")
    db_session.add(theirs)
    db_session.commit()
    assert client.delete(f"/scheme-rules/{theirs.id}", headers=team["mgr"]).status_code == 404
    assert client.delete(f"/scheme-rules/{seen['id']}", headers=team["mgr"]).status_code == 204
    assert client.get("/scheme-rules", headers=team["desk"]).json() == []
