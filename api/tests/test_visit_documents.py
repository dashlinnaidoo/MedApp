# ruff: noqa: F811
"""Documents a patient prints themselves, and the links that open them from the app."""

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from app import document_links
from app.models import DocumentLink, Patient

from .checkout_kit import amend, approved, h, pay, signed  # noqa: F401
from .test_jobs import own_db  # noqa: F401

SICK = {"sick_note_days": 3, "sick_note_from": "2026-12-18", "prescriptions": []}


def document(client, h, c, kind, who="sarah", expect=200):
    r = client.get(f"/portal/visits/{c['id']}/documents/{kind}", headers=h[who])
    assert r.status_code == expect, r.text
    return r.json()


def link(client, h, kind, id_, who="sarah", expect=201):
    r = client.post("/portal/documents/link", json={"kind": kind, "id": id_}, headers=h[who])
    assert r.status_code == expect, r.text
    return r.json()


def token(made):
    path, _, secret = made["path"].partition("#")
    assert path == "/document"
    return secret


def open_(client, secret, expect=200):
    r = client.post("/portal/documents/open", json={"token": secret})
    assert r.status_code == expect, r.text
    return r.json()


def test_certificate_has_what_rule_16_asks_for(client, h):
    c = signed(client, h, **SICK, sick_note_fitness="light_duty")
    d = document(client, h, c, "certificate")
    assert d["practice"]["name"] and d["practice"]["address"] == "12 Church Street"
    assert d["doctor_name"] == "Dr Priya Patel" and d["doctor_qualification"] == "MBChB"
    assert d["doctor_hpcsa_number"] == "MP0000001" and d["issued_on"]
    assert (d["patient"]["first_name"], d["patient"]["last_name"]) == ("Sarah", "Example")
    cert = d["certificate"]
    assert cert["examined_at"] and cert["fitness"] == "light_duty" and cert["days"] == 3
    assert (cert["first_day"], cert["last_day"]) == ("2026-12-18", "2026-12-20")


def test_the_illness_is_hidden_on_every_route_unless_the_patient_agreed(client, h):
    c = signed(client, h, **SICK)
    made = link(client, h, "certificate", c["id"])
    for text in (json.dumps(document(client, h, c, "certificate")), json.dumps(open_(client, token(made)))):
        assert '"illness": null' in text
        assert "hypertension" not in text.lower() and "I10" not in text

    amend(client, h, c, sick_note_show_diagnosis=True)
    shown = "Essential (primary) hypertension"
    assert document(client, h, c, "certificate")["certificate"]["illness"] == shown
    # The patient changes their mind: also for a link that was made before that.
    made = link(client, h, "certificate", c["id"])
    amend(client, h, c, sick_note_show_diagnosis=False)
    assert open_(client, token(made))["document"]["certificate"]["illness"] is None


def test_prescription_is_a_copy_with_the_day_it_was_issued(client, h):
    c = signed(client, h)
    d = document(client, h, c, "prescription")
    assert d["prescription"]["is_copy"] is True and d["issued_on"] == c["signed_at"]
    assert d["prescription"]["lines"][0]["medicine"] == "Amlodipine 5mg"
    assert d["patient"]["address"] == "1 Oak Road"
    assert "I10" not in json.dumps(d)


def test_invoice_and_receipt(client, h):
    c = signed(client, h)
    document(client, h, c, "invoice", expect=404)  # not approved yet
    inv = pay(client, h, approved(client, h, c), 10000)
    d = document(client, h, c, "invoice")["invoice"]
    assert d["number"] == inv["number"] and d["lines"][0]["unit_cents"] == 50000
    assert (d["paid_cents"], d["to_send_cents"], d["owed_cents"]) == (10000, 40000, 0)
    receipt = inv["payments"][0]["id"]
    out = open_(client, token(link(client, h, "receipt", receipt)))
    assert out["receipt"]["amount_cents"] == 10000 and out["document"] is None


def test_documents_that_are_not_there(client, h):
    c = signed(client, h, prescriptions=[])
    for kind in ("prescription", "certificate", "invoice"):
        document(client, h, c, kind, expect=404)
        link(client, h, kind, c["id"], expect=404)
    document(client, h, c, "letter", expect=422)


def test_somebody_elses_documents(client, h):
    c = signed(client, h, sick_note_days=1)
    receipt = pay(client, h, approved(client, h, c), 100)["payments"][0]["id"]
    for kind in ("prescription", "certificate", "invoice"):
        document(client, h, c, kind, who="peter", expect=404)
        link(client, h, kind, c["id"], who="peter", expect=404)
    link(client, h, "receipt", receipt, who="peter", expect=404)
    assert client.post("/portal/documents/link", json={"kind": "invoice", "id": c["id"]}).status_code == 401
    child = signed(client, h, h["lily_id"])
    assert document(client, h, child, "prescription")["patient"]["first_name"] == "Lily"


def test_a_link_works_once(client, h, db_session):
    c = signed(client, h)
    secret = token(link(client, h, "prescription", c["id"]))
    row = db_session.query(DocumentLink).one()
    assert secret not in row.token_hash  # a leaked database opens nothing
    assert open_(client, secret)["document"]["kind"] == "prescription"
    assert "open it again" in open_(client, secret, expect=404)["detail"].lower()
    open_(client, "x" * 40, expect=404)


def test_a_link_runs_out(client, h, db_session):
    c = signed(client, h)
    made = link(client, h, "prescription", c["id"])
    left = datetime.fromisoformat(made["expires_at"]) - datetime.now(timezone.utc)
    assert timedelta(minutes=4) < left <= timedelta(minutes=5)
    db_session.query(DocumentLink).one().expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    open_(client, token(made), expect=404)


def test_a_link_checks_again_who_may_see_it(client, h, db_session):
    c = signed(client, h, h["lily_id"])
    secret = token(link(client, h, "prescription", c["id"]))
    db_session.get(Patient, h["lily_id"]).guardian_patient_id = h["peter_id"]
    db_session.commit()
    open_(client, secret, expect=404)


def test_two_openings_at_once(own_db):
    with own_db() as db:
        from .conftest import make_practice

        practice = make_practice(db)
        p = Patient(
            practice_id=practice.id, first_name="A", last_name="B",
            date_of_birth=datetime(1990, 1, 1).date(),
        )
        db.add(p)
        db.flush()
        secret, _ = document_links.make(db, p, "prescription", "x")
        db.commit()
    start, got = threading.Barrier(4), []

    def use():
        with own_db() as db:
            start.wait()
            row = document_links.use(db, secret)
            db.commit()
            got.append(row is not None)

    threads = [threading.Thread(target=use) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(got) == [False, False, False, True]


@pytest.mark.parametrize("role", ["desk", "doc"])
def test_staff_sign_in_opens_nothing_here(client, h, role):
    c = signed(client, h)
    document(client, h, c, "prescription", who=role, expect=401)
