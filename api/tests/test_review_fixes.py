# ruff: noqa: F811
"""Problems found when the whole release was reviewed, one test for each."""

import threading

import pytest
from fastapi import HTTPException

from app import assistant, claims, repeats
from app.billing import next_invoice_number
from app.models import Consultation, Invoice, Patient, Role, StaffUser
from app.routers.visits import bill_patient

from .checkout_kit import amend, change, h, signed  # noqa: F401
from .claims_kit import claim_of, fresh, team, visit
from .conftest import make_practice, make_staff
from .test_conversations import open_tasks, reply, sarah, write  # noqa: F401
from .test_conversations import team as msg_team  # noqa: F401
from .test_jobs import own_db  # noqa: F401
from .test_repeats import ask, decide

# --- a visit that the patient pays for themselves ------------------------------------------


def to(client, t, inv, bill_to):
    r = client.patch(f"/consultations/{inv.consultation_id}", headers=t["doc"],
                     json={"bill_to": bill_to, "amendment_reason": "The patient asked"})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("approve_first", [False, True])
def test_a_visit_changed_to_private_is_not_claimed(client, db_session, practice, approve_first):
    t = team(client, db_session, practice)
    inv = visit(db_session, practice)
    claim = claim_of(client, t, inv)
    if approve_first:
        assert client.post(f"/invoices/{inv.id}/approve", headers=t["bill"]).status_code == 200
    to(client, t, inv, "private")
    assert claim_of(client, t, inv)["status"] == "closed"
    assert fresh(db_session, inv).medical_aid_estimate_cents == 0
    r = client.post(f"/claims/{claim['id']}/sent", json={}, headers=t["bill"])
    assert r.status_code == 409 and "patient pays" in r.json()["detail"]
    assert client.get(f"/invoices/{inv.id}", headers=t["bill"]).json()["claim_status"] == "not_submitted"
    # The patient changes their mind.
    to(client, t, inv, "medical_aid")
    back = claim_of(client, t, inv)
    assert (back["status"], back["claimed_cents"]) == ("ready", 50000)
    assert client.post(f"/claims/{claim['id']}/sent", json={}, headers=t["bill"]).status_code == 200


def test_a_later_change_to_the_notes_leaves_the_claim_alone(client, db_session, practice):
    t = team(client, db_session, practice)
    inv = visit(db_session, practice)
    claim_of(client, t, inv)
    client.post(f"/invoices/{inv.id}/bill-patient", headers=t["desk"])
    r = client.patch(f"/consultations/{inv.consultation_id}", headers=t["doc"],
                     json={"notes": "More", "amendment_reason": "Forgot"})
    assert r.status_code == 200
    assert claim_of(client, t, inv)["status"] == "closed"


def test_billing_sets_the_medical_aid_part_to_nothing(client, db_session, practice):
    t = team(client, db_session, practice)
    inv = visit(db_session, practice)
    claim_of(client, t, inv)

    def part(cents):
        r = client.patch(f"/invoices/{inv.id}", json={"medical_aid_estimate_cents": cents}, headers=t["bill"])
        assert r.status_code == 200, r.text
        return claim_of(client, t, inv)

    assert part(0)["status"] == "closed"
    again = part(30000)
    assert (again["status"], again["claimed_cents"]) == ("ready", 30000)


def together(own_db, *presses):
    """Everyone presses at the same moment. Returns what each of them got."""
    results, start = [], threading.Barrier(len(presses))

    def run(press):
        with own_db() as db:
            start.wait()
            try:
                results.append(press(db))
                db.commit()
            except HTTPException as e:
                db.rollback()
                results.append(e.status_code)

    threads = [threading.Thread(target=run, args=(p,)) for p in presses]
    for x in threads:
        x.start()
    for x in threads:
        x.join()
    return results


def test_billing_the_patient_and_the_scheme_together(own_db):
    with own_db() as db:
        practice = make_practice(db)
        practice.bhf_practice_number = "1234567"
        make_staff(db, practice, "doc@a.test", Role.doctor).hpcsa_number = "MP1"
        desk = make_staff(db, practice, "desk@a.test").id
        from .test_claims import visit_with_price

        ids = []
        for n in range(6):
            inv = visit(db, practice) if n else visit_with_price(db, practice)
            claims.ensure_claim(db, inv)
            ids.append(inv.id)
        db.commit()

    for inv_id in ids:
        def send(db, inv_id=inv_id):
            user, inv = db.get(StaffUser, desk), db.get(Invoice, inv_id)
            claims.mark_sent(db, claims.ensure_claim(db, inv), user, via=None, reference=None, sent_on=None,
                             confirm_warnings=True)
            return "sent"

        def bill(db, inv_id=inv_id):
            bill_patient(inv_id, db.get(StaffUser, desk), db)
            return "billed"

        together(own_db, send, bill)
        with own_db() as db:
            inv = db.get(Invoice, inv_id)
            claim = claims.claim_for(db, inv)
            state = claim.status, inv.medical_aid_estimate_cents > 0
            assert state in (("submitted", True), ("closed", False))


def test_invoices_made_together_get_their_own_numbers(own_db):
    with own_db() as db:
        practice = make_practice(db)
        make_staff(db, practice, "doc@a.test", Role.doctor)
        from .claims_kit import make_patient

        pid, patient = practice.id, make_patient(db, practice).id

    def make(db):
        number = next_invoice_number(db, pid)
        db.add(Invoice(practice_id=pid, patient_id=patient, account_holder_id=patient, number=number))
        db.flush()
        return number

    assert len(set(together(own_db, *[make] * 5))) == 5


# --- safety --------------------------------------------------------------------------------


@pytest.mark.parametrize(("medicine", "allergy", "clash"), [
    ("Amlodipine 5mg", "amlodipine", True),
    ("Augmentin 625mg", "Penicillin", True),
    ("Myprodol", "Codeine", True),
    ("Amlodipine 5mg", "Penicillin", False),
    ("Amlodipine 5mg", " ", False),
])
def test_allergy_clash(medicine, allergy, clash):
    assert repeats.allergy_clash(medicine, [allergy]) == (allergy if clash else None)


def test_a_repeat_the_patient_is_allergic_to(client, h, db_session):
    req = ask(client, h, signed(client, h))
    p = db_session.get(Patient, db_session.query(Consultation).one().patient_id)
    p.allergies = ["Amlodipine"]
    db_session.commit()
    seen = client.get(f"/repeats/{req['id']}", headers=h["doc"]).json()
    assert seen["warnings"][0] == "The patient is allergic to Amlodipine."
    assert "allergic" in decide(client, h, req, "approve", expect=409)["detail"]
    decide(client, h, req, "approve", confirm=True)


@pytest.mark.parametrize("text", [
    "ek het borspyn", "my bors is seer", "my kind het 'n stuip", "baby is blue", "my baba is blou",
    "hy kry nie asem nie", "sy haal nie asem nie", "ek bloei baie", "dit hou nie op bloei nie",
    "my pa is flou", "ek wil nie meer lewe nie", "ek wil myself doodmaak", "selfmoord",
    "sy het gif gedrink", "bel 'n ambulans", "sy gesig is skielik lam",
])
def test_emergencies_in_afrikaans(text):
    assert assistant.is_emergency(text)


@pytest.mark.parametrize("text", [
    "Ek wil 'n afspraak maak", "Hoe laat maak julle oop?", "My rekening is verkeerd",
    "ek voel flouerig oor die prys",
    "Is julle Saterdag oop?", "Kan ek my bloedtoets se uitslag kry?", "the blue form is missing",
])
def test_not_emergencies_in_afrikaans(text):
    assert not assistant.is_emergency(text)


def test_a_second_emergency_message_asks_reception_to_phone_again(client, db_session, msg_team, sarah):
    _, me = sarah
    conv = write(client, me, "other", "my chest hurts")
    [phone] = [t for t in open_tasks(db_session) if t.kind == "emergency_message"]
    r = client.post(f"/tasks/{phone.id}/done", json={"outcome": "Phoned"}, headers=msg_team["desk"])
    assert r.status_code == 200, r.text
    reply(client, me, conv["id"], "I can't breathe", portal=True)
    assert sorted(t.kind for t in open_tasks(db_session)) == ["emergency_message", "medical_message"]


def test_a_changed_follow_up_is_invited_again(client, h, db_session):
    from datetime import datetime, timezone

    c = signed(client, h, follow_up="2 weeks")
    change(db_session, c, follow_up_invited_at=datetime.now(timezone.utc))
    amend(client, h, c, follow_up="3 months")
    db_session.expire_all()
    assert db_session.get(Consultation, c["id"]).follow_up_invited_at is None


# --- signing in ----------------------------------------------------------------------------


def test_a_stranger_cannot_use_up_someones_codes(client, db_session, practice, monkeypatch):
    from app.config import get_settings
    from app.models import Attempt

    monkeypatch.setattr(get_settings(), "trusted_proxies", 1)

    def code(place):
        return client.post("/portal/login/request-code", headers={"X-Forwarded-For": place},
                           json={"practice_id": practice.id, "mobile_number": "0820000001"}).status_code

    def later():
        from datetime import timedelta

        for a in db_session.query(Attempt):
            a.at -= timedelta(minutes=16)
        db_session.commit()

    for _ in range(10):
        assert code("10.0.0.1") == 202
        later()
    assert code("10.0.0.1") == 429
    assert code("10.0.0.2") == 202


def test_the_patient_website_shows_the_practices_own_name(client, sarah, practice):
    r = client.get("/portal/practice", headers=sarah[1])
    assert r.json() == {"name": practice.name}
