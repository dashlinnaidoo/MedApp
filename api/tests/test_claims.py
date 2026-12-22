"""Recording a medical aid claim: who sent it, what the scheme said, and what happens next."""

import threading
from datetime import timedelta

import pytest
from fastapi import HTTPException

from app import claims
from app.billing import draft_from_consultation
from app.claims import local_day
from app.models import (
    Claim,
    ClaimEvent,
    Consultation,
    Invoice,
    InvoiceStatus,
    Patient,
    Payment,
    Role,
    StaffUser,
)

from .claims_kit import answer, claim_of, fresh, make_patient, pay, post, sent, tasks, team, visit
from .conftest import login, make_practice, make_staff
from .test_jobs import own_db  # noqa: F401


@pytest.fixture()
def h(client, db_session, practice):
    return team(client, db_session, practice)


def status_of(client, h, inv):
    return claim_of(client, h, inv)["status"]


# --- the steps ----------------------------------------------------------------


def test_a_claim_from_ready_to_paid(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = claim_of(client, h, inv)
    assert (c["status"], c["attempt"], c["claimed_cents"], c["scheme"], c["member_number"]) == (
        "ready",
        0,
        50000,
        "Bonitas",
        "B100",
    )
    c = sent(client, h, inv, via="email", reference=" REF-9 ")
    assert (c["status"], c["attempt"], c["scheme_reference"]) == ("submitted", 1, "REF-9")
    assert fresh(db_session, inv).status == InvoiceStatus.approved and inv.claim_status == "submitted"
    assert answer(client, h, c, "pending")["status"] == "pending"
    assert answer(client, h, c, "accepted", approved_cents=50000)["approved_cents"] == 50000
    pay(client, h, c, 50000)
    assert status_of(client, h, inv) == "paid" and fresh(db_session, inv).claim_status == "paid"


def test_steps_that_are_not_allowed(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = claim_of(client, h, inv)
    # Nothing was sent yet.
    for status in ("pending", "accepted"):
        answer(client, h, c, status, expect=409)
    answer(client, h, c, "rejected", category="other", reason="x", expect=409)
    sent(client, h, inv)
    post(client, h, f"/claims/{c['id']}/sent", expect=409)
    answer(client, h, c, "pending")
    answer(client, h, c, "pending", expect=409)
    post(client, h, f"/claims/{c['id']}/sent", expect=409)
    post(client, h, f"/claims/{c['id']}/settle", {"outcome": "patient_owes"}, expect=409)
    answer(client, h, c, "accepted")
    answer(client, h, c, "pending", expect=409)
    pay(client, h, c, 50000)
    for status in ("pending", "accepted"):
        answer(client, h, c, status, expect=409)
    post(client, h, f"/claims/{c['id']}/sent", expect=409)


def test_accepted_and_then_refused(client, db_session, practice, h):
    """Schemes do this: the claim was accepted, and the statement says they pay nothing."""
    inv = visit(db_session, practice)
    c = sent(client, h, inv)
    answer(client, h, c, "accepted")
    assert answer(client, h, c, "rejected", category="benefits_exhausted")["status"] == "rejected"


def test_a_rejection_needs_a_reason(client, db_session, practice, h):
    c = sent(client, h, visit(db_session, practice))
    answer(client, h, c, "rejected", expect=422)
    answer(client, h, c, "rejected", category="other", expect=422)
    answer(client, h, c, "rejected", category="made_up", reason="x", expect=422)
    c = answer(client, h, c, "rejected", category="duplicate")
    assert c["rejection_label"] == "Duplicate claim" and c["advice"]


def test_the_history_says_who_when_and_the_reference(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = sent(client, h, inv, reference="S-77")
    answer(client, h, c, "pending", reference="Q-1", note="They will phone back.")
    events = claim_of(client, h, inv)["events"]
    assert [(e["event"], e["reference"], e["actor_name"]) for e in events[-2:]] == [
        ("sent", "S-77", "bill@a.test"),
        ("pending", "Q-1", "bill@a.test"),
    ]
    assert events[-1]["note"] == "They will phone back." and events[-1]["at"]


def test_resending_a_corrected_claim_is_attempt_two(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = sent(client, h, inv, reference="FIRST")
    answer(client, h, c, "rejected", category="dependant_code", reason="Code 01 not on file")
    c = sent(client, h, inv, reference="SECOND")
    assert (c["status"], c["attempt"], c["scheme_reference"]) == ("submitted", 2, "SECOND")
    assert c["rejection_category"] is None and c["rejection_reason"] is None
    events = claim_of(client, h, inv)["events"]
    assert [e["reference"] for e in events if e["event"] == "sent"] == ["FIRST", "SECOND"]
    assert "Code 01 not on file" in next(e["note"] for e in events if e["event"] == "rejected")
    assert fresh(db_session, inv).claim_note is None or "Code 01" not in inv.claim_note


def test_sent_on_is_a_real_day(client, db_session, practice, h):
    inv = visit(db_session, practice, days_ago=5)
    c = claim_of(client, h, inv)
    today = local_day()
    for bad in (today + timedelta(days=1), today - timedelta(days=9)):
        post(client, h, f"/claims/{c['id']}/sent", {"sent_on": bad.isoformat()}, expect=422)
    day = today - timedelta(days=2)
    c = sent(client, h, inv, sent_on=day.isoformat())
    assert c["submitted_at"][:10] == day.isoformat()
    assert c["follow_up_on"] == (day + timedelta(days=14)).isoformat()


def test_the_doctors_correction_reaches_a_rejected_claim(client, db_session, practice, h):
    """The invoice was approved, so nothing else would bring the new code across."""
    inv = visit(db_session, practice, diagnoses=("I10",))
    c = sent(client, h, inv)
    r = client.patch(
        f"/consultations/{inv.consultation_id}",
        headers=h["doc"],
        json={"diagnoses": [{"code": "J06.9"}], "amendment_reason": "Wrong code"},
    )
    assert r.status_code == 200
    assert fresh(db_session, inv).icd10_codes == ["I10"]  # what the scheme has now
    answer(client, h, c, "rejected", category="diagnosis_code")
    c = claim_of(client, h, inv)
    assert c["icd10_codes"] == ["J06.9"] and c["events"][-1]["event"] == "codes_corrected"
    assert fresh(db_session, inv).icd10_codes == ["J06.9"]
    assert claim_of(client, h, inv)["events"] == c["events"]  # noted once


# --- two people at once ---------------------------------------------------------


def test_two_people_mark_it_as_sent_together(own_db):  # noqa: F811
    with own_db() as db:
        practice = make_practice(db)
        practice.bhf_practice_number = "1234567"
        make_staff(db, practice, "doc@a.test", Role.doctor).hpcsa_number = "MP1"
        desk = make_staff(db, practice, "desk@a.test").id
        inv = visit_with_price(db, practice)
        claims.ensure_claim(db, inv)
        db.commit()
        inv_id = inv.id
    results, start = [], threading.Barrier(4)

    def press():
        with own_db() as db:
            user, inv = db.get(StaffUser, desk), db.get(Invoice, inv_id)
            start.wait()
            try:
                claim = claims.ensure_claim(db, inv)
                claims.mark_sent(db, claim, user, via="website", reference="A", sent_on=None)
                db.commit()
                results.append("sent")
            except HTTPException as e:
                db.rollback()
                results.append((e.status_code, e.detail))

    threads = [threading.Thread(target=press) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    refused = [r for r in results if r != "sent"]
    assert results.count("sent") == 1 and len(refused) == 3
    assert all(code == 409 and "already marked as sent" in text for code, text in refused)
    with own_db() as db:
        assert db.query(Claim).count() == 1 and db.query(Claim).one().attempt == 1
        assert db.query(ClaimEvent).filter_by(event="sent").count() == 1


def test_two_people_open_the_same_new_claim_together(own_db):  # noqa: F811
    with own_db() as db:
        practice = make_practice(db)
        make_staff(db, practice, "doc@a.test", Role.doctor)
        inv_id = visit_with_price(db, practice).id
    ids, start = [], threading.Barrier(4)

    def look():
        with own_db() as db:
            inv = db.get(Invoice, inv_id)
            start.wait()
            claim = claims.ensure_claim(db, inv)
            db.commit()
            ids.append(claim.id)

    threads = [threading.Thread(target=look) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ids) == 4 and len(set(ids)) == 1


def visit_with_price(db, practice):
    from app.models import Tariff

    db.add(Tariff(practice_id=practice.id, code="0190", description="GP consultation", amount_cents=50000))
    db.commit()
    return visit(db, practice)


# --- void, old invoices, no charge ------------------------------------------------


def test_voiding_the_invoice_closes_the_claim_and_its_tasks(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = sent(client, h, inv)
    answer(client, h, c, "rejected", category="duplicate")
    key = f"claim_fix:{c['id']}"
    assert len(tasks(db_session, key)) == 1
    post(client, h, f"/invoices/{inv.id}/void")
    assert status_of(client, h, inv) == "closed"
    assert tasks(db_session, key) == []
    post(client, h, f"/claims/{c['id']}/sent", expect=409)


@pytest.mark.parametrize(
    "old, new",
    [
        ("submitted", "submitted"),
        ("accepted", "accepted"),
        ("rejected", "rejected"),
        ("partially_paid", "part_paid"),
        ("paid", "paid"),
        ("not_submitted", "ready"),
    ],
)
def test_an_invoice_from_before_this_update(client, db_session, practice, h, old, new):
    inv = visit(db_session, practice)
    inv.status, inv.claim_status, inv.claim_note = InvoiceStatus.approved, old, "Benefits used up"
    if old in ("paid", "partially_paid"):
        inv.payments.append(
            Payment(
                practice_id=practice.id,
                amount_cents=50000 if old == "paid" else 20000,
                method="medical_aid",
                received_by="x",
            )
        )
    db_session.commit()
    c = claim_of(client, h, inv)
    assert (c["status"], c["claimed_cents"]) == (new, 50000)
    assert claim_of(client, h, inv)["id"] == c["id"]
    if old == "submitted":
        assert c["follow_up_on"] == (local_day() + timedelta(days=14)).isoformat()
        assert answer(client, h, c, "accepted")["status"] == "accepted"
    if old == "rejected":
        assert c["rejection_reason"] == "Benefits used up"
        assert sent(client, h, inv)["attempt"] == 2


def test_a_draft_that_becomes_no_charge_takes_its_claim_along(client, db_session, practice, h):
    inv = visit(db_session, practice)
    claim_of(client, h, inv)
    c = db_session.get(Consultation, inv.consultation_id)
    c.bill_to = "no_charge"
    assert draft_from_consultation(db_session, c) is None
    db_session.commit()
    assert db_session.query(Claim).count() == 0 and db_session.query(Invoice).count() == 0


def test_billing_the_patient_instead_closes_an_unsent_claim(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = claim_of(client, h, inv)
    out = post(client, h, f"/invoices/{inv.id}/bill-patient", who="desk")
    assert (out["claim_status"], out["patient_estimate_cents"]) == ("not_submitted", 50000)
    assert status_of(client, h, inv) == "closed"
    # Pressed by mistake: it was never sent, so it can still be claimed.
    c = sent(client, h, inv)
    assert (c["status"], c["claimed_cents"]) == ("submitted", 50000)


def test_a_private_patient_has_no_claim(client, db_session, practice, h):
    p = make_patient(db_session, practice, medical_aid_scheme=None, medical_aid_number=None)
    inv = visit(db_session, practice, p, bill_to="private")
    r = client.get(f"/invoices/{inv.id}/claim", headers=h["bill"])
    assert r.status_code == 422 and "Bill the patient" in r.json()["detail"]
    assert client.get("/claims", headers=h["bill"]).json() == []


# --- who may do what ----------------------------------------------------------------


def test_reception_marks_as_sent_but_does_not_record_answers(client, db_session, practice, h):
    inv = visit(db_session, practice)
    r = client.post(
        f"/invoices/{inv.id}/send-to-medical-aid",
        headers=h["desk"],
        json={"via": "website", "reference": "S-5", "sent_on": local_day().isoformat()},
    )
    assert r.status_code == 200 and r.json()["claim_status"] == "submitted"
    c = claim_of(client, h, inv, "desk")
    assert c["scheme_reference"] == "S-5"
    for path, body in (
        (f"/claims/{c['id']}/response", {"status": "accepted"}),
        (f"/claims/{c['id']}/settle", {"outcome": "write_off"}),
        ("/claims/remittance", {}),
    ):
        assert client.post(path, json=body, headers=h["desk"]).status_code == 403
    for who in ("doc", "nurse"):
        assert client.get("/claims", headers=h[who]).status_code == 403
        assert client.post(f"/claims/{c['id']}/sent", json={}, headers=h[who]).status_code == 403
    assert answer(client, h, c, "accepted")["status"] == "accepted"
    assert (
        client.post(
            f"/claims/{c['id']}/response",
            json={"status": "rejected", "category": "duplicate"},
            headers=h["mgr"],
        ).status_code
        == 200
    )


def test_another_practice_sees_nothing(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = sent(client, h, inv)
    other = make_practice(db_session, "Practice B")
    make_staff(db_session, other, "bill@b.test", Role.billing_admin)
    b = login(client, "bill@b.test")
    assert client.get("/claims", headers=b).json() == []
    assert client.get("/claims/summary", headers=b).json()["waiting"] == {"count": 0, "cents": 0}
    assert client.get(f"/claims/{c['id']}", headers=b).status_code == 404
    assert client.get(f"/invoices/{inv.id}/claim", headers=b).status_code == 404
    assert client.patch(f"/claims/{c['id']}", json={}, headers=b).status_code == 404
    for path, body in (
        (f"/claims/{c['id']}/sent", {}),
        (f"/claims/{c['id']}/response", {"status": "accepted"}),
        (f"/claims/{c['id']}/settle", {"outcome": "write_off"}),
        (f"/invoices/{inv.id}/send-to-medical-aid", {}),
        (
            "/claims/remittance",
            {
                "scheme": "Bonitas",
                "reference": "R",
                "paid_on": local_day().isoformat(),
                "items": [{"claim_id": c["id"], "paid_cents": 5}],
            },
        ),
    ):
        assert client.post(path, json=body, headers=b).status_code == 404, path


# --- words ---------------------------------------------------------------------------


def test_the_patient_never_sees_why_a_scheme_refused():
    words = {s: claims.portal_status(Claim(status=s)) for s in claims.STATUSES}
    assert all(words.values())
    assert "reject" not in " ".join(words.values()).lower()
    assert words["submitted"] == words["pending"] and words["rejected"] == words["part_paid"]


def test_next_step_for_every_status(client, db_session, practice, h):
    assert all(claims.next_step(Claim(status=s, scheme="Bonitas"), []) for s in claims.STATUSES)
    problem = claims.Problem("no_icd10", "The claim has no diagnosis code.", None)
    assert claims.next_step(Claim(status="needs_correction"), [problem]) == problem.message


def test_a_corrected_member_number_shows_on_a_rejected_claim(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = sent(client, h, inv)
    answer(client, h, c, "rejected", category="member_details")
    db_session.get(Patient, inv.patient_id).medical_aid_number = "B200"
    db_session.commit()
    assert claim_of(client, h, inv)["member_number"] == "B200"


def test_a_late_answer_changes_the_next_step():
    c = Claim(status="submitted", scheme="Bonitas", follow_up_on=local_day() + timedelta(days=1))
    assert claims.next_step(c, []).startswith("Wait for")
    c.follow_up_on = local_day()
    assert claims.next_step(c, []) == "Ask Bonitas for an answer, then record it."
