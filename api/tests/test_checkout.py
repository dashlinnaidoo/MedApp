# ruff: noqa: F811
"""Everything about a finished visit in one place, for the patient."""

from datetime import timedelta

from app.claims import local_day
from app.models import Appointment, AuditLog, Patient, StaffUser, VisitType

from .checkout_kit import amend, approved, change, checkout, h, invoice, pay, signed  # noqa: F401
from .claims_kit import answer, claim_of, post
from .conftest import add_all_day_schedule
from .test_booking import at


def money(out):
    b = out["bill"]
    return b["total_cents"], b["to_send_cents"], b["with_medical_aid_cents"], b["paid_cents"], b["owed_cents"]


def sent_claim(client, h, inv):
    client.post(f"/patients/{h['sarah_id']}/medical-aid/verify", json={"verified": True}, headers=h["desk"])
    claim = claim_of(client, h, inv_obj(inv))
    return post(client, h, f"/claims/{claim['id']}/sent", {"via": "website", "reference": "S-1"})


def inv_obj(inv):
    return type("Inv", (), {"id": inv["id"]})


def test_private_visit(client, h):
    c = signed(client, h, bill_to="private", patient_summary="Your blood pressure is a little high.")
    out = checkout(client, h, c)
    assert out["bill"]["state"] == "being_prepared" and money(out) == (0, 0, 0, 0, 0)
    assert out["summary"] == "Your blood pressure is a little high."
    assert out["doctor_name"] == "Dr Priya Patel" and out["patient_name"] == "Sarah Example"
    assert out["medicines"][0]["line"] == "Amlodipine 5mg, 1 tablet oral once a day for 30 days"
    assert out["medicines"][0]["instructions"] == "Take in the morning"

    inv = approved(client, h, c)
    out = checkout(client, h, c)
    assert out["bill"]["state"] == "ready" and out["bill"]["claim_status"] == ""
    assert money(out) == (50000, 0, 0, 0, 50000)
    paid = pay(client, h, inv, 20000)
    out = checkout(client, h, c)
    assert money(out) == (50000, 0, 0, 20000, 30000)
    kinds = [(d["kind"], d["id"]) for d in out["documents"]]
    assert kinds == [
        ("invoice", c["id"]),
        ("prescription", c["id"]),
        ("receipt", paid["payments"][0]["id"]),
    ]


def test_the_doctors_own_notes_never_show(client, h):
    c = signed(client, h, patient_summary="All fine.")
    text = client.get(f"/portal/visits/{c['id']}/checkout", headers=h["sarah"]).text
    assert "Staff only note" not in text and "Heart sounds" not in text and "Less salt" not in text


def test_claimed_visit_from_unsent_to_refused(client, h):
    c = signed(client, h)
    inv = approved(client, h, c)
    out = checkout(client, h, c)
    # Approved but not sent: not the patient's to pay now.
    assert money(out) == (50000, 50000, 0, 0, 0)
    assert out["bill"]["claim_status"] == "Not sent to your medical aid yet"
    st = client.get("/portal/statement", headers=h["sarah"]).json()
    assert st["balance_cents"] == 0 and st["to_send_medical_aid_cents"] == 50000

    claim = sent_claim(client, h, inv)
    out = checkout(client, h, c)
    assert money(out) == (50000, 0, 50000, 0, 0)
    assert out["bill"]["claim_status"] == "Waiting for your medical aid"

    answer(client, h, claim, "rejected", category="benefits_exhausted", reason="Fraud suspected")
    r = client.get(f"/portal/visits/{c['id']}/checkout", headers=h["sarah"])
    assert r.json()["bill"]["claim_status"] == (
        "Your medical aid didn't approve this claim. The practice is looking into it."
    )
    assert "Fraud" not in r.text and "Benefits" not in r.text and "exhausted" not in r.text
    assert money(r.json()) == (50000, 0, 50000, 0, 0)

    post(client, h, f"/claims/{claim['id']}/settle", {"outcome": "patient_owes"})
    out = checkout(client, h, c)
    assert money(out) == (50000, 0, 0, 0, 50000) and out["bill"]["claim_status"] == ""


def test_the_patients_part_is_owed_while_the_rest_is_to_be_sent(client, h):
    c = signed(client, h)
    inv = invoice(client, h, c)
    client.patch(f"/invoices/{inv['id']}", json={"medical_aid_estimate_cents": 40000}, headers=h["bill"])
    inv = approved(client, h, c)
    assert money(checkout(client, h, c)) == (50000, 40000, 0, 0, 10000)
    pay(client, h, inv, 10000)
    assert money(checkout(client, h, c)) == (50000, 40000, 0, 10000, 0)
    pay(client, h, inv, 40000)  # the patient chose to pay all of it
    assert money(checkout(client, h, c)) == (50000, 0, 0, 50000, 0)


def test_no_charge_and_voided(client, h):
    c = signed(client, h, bill_to="no_charge")
    out = checkout(client, h, c)
    assert out["bill"]["state"] == "no_charge" and [d["kind"] for d in out["documents"]] == ["prescription"]

    c = signed(client, h, prescriptions=[])
    inv = approved(client, h, c)
    client.post(f"/invoices/{inv['id']}/void", headers=h["bill"])
    out = checkout(client, h, c)
    assert out["bill"]["state"] == "cancelled" and money(out) == (0, 0, 0, 0, 0)
    assert out["documents"] == []


def test_a_childs_visit_and_someone_elses(client, h, db_session):
    c = signed(client, h, h["lily_id"], bill_to="private")
    approved(client, h, c)
    out = checkout(client, h, c)
    assert out["patient_name"] == "Lily Example" and money(out)[4] == 50000
    checkout(client, h, c, who="peter", expect=404)
    assert client.get("/portal/visits/nothing/checkout", headers=h["sarah"]).status_code == 404
    assert client.get(f"/portal/visits/{c['id']}/checkout").status_code == 401
    assert client.get(f"/portal/visits/{c['id']}/checkout", headers=h["doc"]).status_code == 401
    seen = db_session.query(AuditLog).filter_by(entity="visit_checkout", entity_id=c["id"]).all()
    assert [a.actor for a in seen] == [f"patient:{h['sarah_id']}"]


def test_an_account_that_is_somebody_elses(client, h, db_session):
    """She pays her own way now, but this visit was on her mother's account."""
    c = signed(client, h, h["lily_id"], bill_to="private")
    approved(client, h, c)
    lily = db_session.get(Patient, h["lily_id"])
    lily.guardian_patient_id = h["peter_id"]
    db_session.commit()
    out = checkout(client, h, c, who="peter")
    assert out["bill"]["state"] == "other_account" and money(out) == (0, 0, 0, 0, 0)
    assert "invoice" not in [d["kind"] for d in out["documents"]]
    checkout(client, h, c, expect=404)


def test_an_unsigned_visit_is_not_there_yet(client, h):
    c = client.post("/consultations", json={"patient_id": h["sarah_id"]}, headers=h["doc"]).json()
    checkout(client, h, c, expect=404)


def test_amending_shows_the_current_version_marked_updated(client, h):
    c = signed(client, h)
    out = checkout(client, h, c)
    assert out["updated_at"] is None and "Amlodipine" in out["summary"]
    amend(client, h, c, notes="Another staff note", billing_note="x")
    assert checkout(client, h, c)["updated_at"] is None

    new = {"medicine": "Enalapril 10mg", "dose": "1 tablet"}
    amend(client, h, c, prescriptions=[new])
    out = checkout(client, h, c)
    assert out["updated_at"] is not None
    assert [m["medicine"] for m in out["medicines"]] == ["Enalapril 10mg"]
    # The summary the app wrote from the old prescription is written again.
    assert "Enalapril" in out["summary"] and "Amlodipine" not in out["summary"]


def test_the_doctors_own_summary_is_kept_when_amending(client, h):
    c = signed(client, h, patient_summary="In my own words.")
    amend(client, h, c, prescriptions=[])
    assert checkout(client, h, c)["summary"] == "In my own words."


def test_follow_up_with_a_book_link(client, h, db_session):
    today = local_day()
    c = signed(client, h, follow_up="In 2 weeks", bill_to="private")
    out = checkout(client, h, c)["follow_up"]
    # Signing works out the date from what the doctor chose.
    due = (today + timedelta(days=14)).isoformat()
    assert out["text"] == "In 2 weeks" and out["due"] == due and out["booked_for"] is None
    assert out["book"]["day"] == due and out["book"]["practitioner_id"] == h["doc_id"]

    db_session.add(VisitType(practice_id=h["practice"].id, name="Follow-up", minutes=15))
    db_session.commit()
    out = checkout(client, h, c)["follow_up"]
    assert out["due"] == (today + timedelta(days=14)).isoformat()
    assert out["book"] == {
        "patient_id": h["sarah_id"],
        "practitioner_id": h["doc_id"],
        "visit_type": "Follow-up",
        "day": out["due"],
    }

    doc = db_session.get(StaffUser, h["doc_id"])
    add_all_day_schedule(db_session, h["practice"], doc)
    when = at(9, day=today + timedelta(days=13))
    r = client.post(
        "/portal/appointments", headers=h["sarah"],
        json={"starts_at": when.isoformat(), "practitioner_id": h["doc_id"]},
    )
    assert r.status_code == 201, r.text
    out = checkout(client, h, c)["follow_up"]
    assert out["booked_for"] is not None and out["book"] is None


def test_no_follow_up_needed(client, h):
    for words in ("", "None needed", "Only if not better"):
        c = signed(client, h, follow_up=words, bill_to="private")
        out = checkout(client, h, c)["follow_up"]
        assert (out is None) if not words or words == "None needed" else out["book"] is None


def test_the_doctor_no_longer_works_here(client, h, db_session):
    c = signed(client, h, follow_up="In 1 week", bill_to="private")
    db_session.get(StaffUser, h["doc_id"]).is_active = False
    db_session.commit()
    assert checkout(client, h, c)["follow_up"]["book"]["practitioner_id"] is None


def test_booking_again_hint(client, h, db_session):
    """What the link in a message opens."""
    c = signed(client, h, follow_up="In 1 week")
    change(db_session, c, follow_up_due=local_day() + timedelta(days=7))
    r = client.get("/portal/book-again", params={"visit": c["id"]}, headers=h["sarah"])
    assert r.status_code == 200 and r.json()["day"] == (local_day() + timedelta(days=7)).isoformat()
    appt = db_session.query(Appointment).filter_by(id=c["appointment_id"]).one()
    r = client.get("/portal/book-again", params={"appointment": appt.id}, headers=h["sarah"])
    assert r.json()["patient_id"] == h["sarah_id"] and r.json()["visit_type"] == appt.consultation_type
    for params in ({"visit": c["id"]}, {"appointment": appt.id}, {}):
        assert client.get("/portal/book-again", params=params, headers=h["peter"]).status_code == 404
