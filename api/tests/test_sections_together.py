# ruff: noqa: F811
"""The parts of a visit that meet: booking, claims, getting ready and messages."""

from app.models import Patient, SchemeRule
from app.readiness import readiness

from .test_booking import at, book, morning, team  # noqa: F401


def test_a_real_benefit_check_shows_in_readiness(client, db_session, team):
    p = db_session.get(Patient, team["sarah_id"])
    p.medical_aid_scheme, p.medical_aid_number = "Demo Health", "M1"
    db_session.commit()
    appt = book(client, team, at(8)).json()
    from app.models import Appointment
    a = db_session.get(Appointment, appt["id"])
    state = lambda: {i.key: i.state for i in readiness(db_session, a).items}["benefits"]  # noqa: E731
    assert state() == "missing"
    r = client.post(f"/patients/{p.id}/benefit-checks", headers=team["desk"], json={
        "membership_status": "active", "covers_cents": 50000, "checked_via": "phone"})
    assert r.status_code == 201, r.text
    db_session.expire_all()
    assert state() == "done"


def test_claiming_notes_and_document_rules_share_one_row(client, db_session, team):
    assert client.put("/scheme-rules", headers=team["mgr"], json={
        "scheme": "Demo Health", "required_documents": ["Referral letter"]}).status_code == 200
    r = client.put("/scheme-rules/claiming", headers=team["mgr"], json={
        "scheme": "Demo Health", "how_to_claim": "On the scheme's website"})
    assert r.status_code == 200, r.text
    rule = db_session.query(SchemeRule).one()
    db_session.refresh(rule)
    assert rule.how_to_claim == "On the scheme's website"
    assert rule.required_documents
