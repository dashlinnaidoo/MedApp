"""Scheme payments, short payments, what the patient owes at each step, and receipts."""

import threading
from datetime import timedelta

import pytest
from fastapi import HTTPException

from app import claims
from app.claims import local_day
from app.models import Claim, Payment, Practice, Role, StaffUser

from .claims_kit import answer, claim_of, fresh, make_patient, pay, post, sent, tasks, team, visit
from .conftest import login, make_practice, make_staff, patient_token
from .test_jobs import own_db  # noqa: F401


@pytest.fixture()
def h(client, db_session, practice):
    return team(client, db_session, practice)


@pytest.fixture()
def sarah(client, db_session, practice, monkeypatch, h):
    """A patient who can read her statement. Returns what she owes and what the scheme has."""
    from app.models import Patient

    me, ph = patient_token(
        client,
        practice,
        monkeypatch,
        medical_aid_scheme="Bonitas",
        medical_aid_number="B100",
        dependant_code="00",
    )
    p = db_session.get(Patient, me["id"])
    post(client, h, f"/patients/{p.id}/medical-aid/verify", {"verified": True})

    def owes():
        s = client.get("/portal/statement", headers=ph).json()
        return s["balance_cents"], s["awaiting_medical_aid_cents"]

    owes.patient, owes.headers = p, ph
    return owes


def test_paid_in_full(client, db_session, practice, h, sarah):
    inv = visit(db_session, practice, sarah.patient)
    c = sent(client, h, inv)
    assert sarah() == (0, 50000)
    answer(client, h, c, "accepted", approved_cents=45000)
    assert sarah() == (0, 50000)  # approving less doesn't bill the patient
    out = pay(client, h, c, 50000)
    assert [x["status"] for x in out] == ["paid"] and sarah() == (0, 0)
    assert tasks(db_session, f"claim_short:{c['id']}") == []


def test_short_and_the_patient_owes_the_rest(client, db_session, practice, h, sarah):
    inv = visit(db_session, practice, sarah.patient)
    c = sent(client, h, inv)
    assert pay(client, h, c, 30000)[0]["status"] == "part_paid"
    assert sarah() == (0, 20000)
    (t,) = tasks(db_session, f"claim_short:{c['id']}")
    assert (t.assigned_role, t.priority) == ("billing_admin", "high")
    done = post(client, h, f"/claims/{c['id']}/settle", {"outcome": "patient_owes"})
    assert done["status"] == "closed" and sarah() == (20000, 0)
    assert tasks(db_session, f"claim_short:{c['id']}") == []
    post(client, h, f"/claims/{c['id']}/settle", {"outcome": "patient_owes"}, expect=409)
    post(client, h, f"/invoices/{inv.id}/payments", {"amount_cents": 20000, "method": "cash"}, who="desk")
    assert sarah() == (0, 0)


def test_short_and_the_practice_asks_the_scheme_again(client, db_session, practice, h, sarah):
    c = sent(client, h, visit(db_session, practice, sarah.patient))
    pay(client, h, c, 30000)
    url = f"/claims/{c['id']}/settle"
    post(client, h, url, {"outcome": "dispute"}, expect=422)  # say what was asked
    out = post(client, h, url, {"outcome": "dispute", "note": "They left out the injection"})
    assert (out["status"], out["attempt"]) == ("submitted", 1) and sarah() == (0, 20000)
    assert out["follow_up_on"] == (local_day() + timedelta(days=14)).isoformat()
    assert tasks(db_session, f"claim_short:{c['id']}") == []
    assert out["events"][-1]["note"] == "They left out the injection"
    assert pay(client, h, c, 20000, reference="EFT-2")[0]["status"] == "paid" and sarah() == (0, 0)


def test_short_and_the_practice_writes_it_off(client, db_session, practice, h, sarah):
    inv = visit(db_session, practice, sarah.patient)
    c = sent(client, h, inv)
    pay(client, h, c, 30000)
    before = client.get("/reports/cash-up", headers=h["bill"]).json()["total_cents"]
    assert post(client, h, f"/claims/{c['id']}/settle", {"outcome": "write_off"})["status"] == "closed"
    assert sarah() == (0, 0)
    paid = {p.method.value: p.amount_cents for p in fresh(db_session, inv).payments}
    assert paid == {"medical_aid": 30000, "credit_note": 20000}
    # No money came in, so the day's takings don't change.
    assert client.get("/reports/cash-up", headers=h["bill"]).json()["total_cents"] == before


def test_a_write_off_leaves_the_patients_own_share(client, db_session, practice, h, sarah):
    post(
        client,
        h,
        f"/patients/{sarah.patient.id}/benefit-checks",
        {"membership_status": "active", "covers_cents": 40000},
        expect=201,
    )
    c = sent(client, h, visit(db_session, practice, sarah.patient))
    assert c["claimed_cents"] == 40000 and sarah() == (10000, 40000)
    pay(client, h, c, 25000)
    assert sarah() == (10000, 15000)
    post(client, h, f"/claims/{c['id']}/settle", {"outcome": "write_off"})
    assert sarah() == (10000, 0)


def test_a_rejected_claim_is_not_billed_to_the_patient_by_itself(client, db_session, practice, h, sarah):
    c = sent(client, h, visit(db_session, practice, sarah.patient))
    answer(client, h, c, "rejected", category="benefits_exhausted")
    assert sarah() == (0, 50000)
    post(client, h, f"/claims/{c['id']}/settle", {"outcome": "patient_owes"})
    assert sarah() == (50000, 0)


def test_the_statement_never_shows_the_patient_a_rejection_reason(client, db_session, practice, h, sarah):
    c = sent(client, h, visit(db_session, practice, sarah.patient))
    answer(client, h, c, "rejected", category="other", reason="Fraud check on member")
    assert "Fraud" not in client.get("/portal/statement", headers=sarah.headers).text


def test_paying_too_much_or_nothing_is_refused(client, db_session, practice, h, sarah):
    c = sent(client, h, visit(db_session, practice, sarah.patient))
    assert "more than" in pay(client, h, c, 50001, expect=409)["detail"]
    assert "rejected" in pay(client, h, c, 0, expect=422)["detail"]
    assert db_session.query(Payment).count() == 0 and sarah() == (0, 50000)


def test_one_payment_for_several_claims_is_all_or_nothing(client, db_session, practice, h):
    a = sent(client, h, visit(db_session, practice))
    p = make_patient(db_session, practice, first_name="Maria")
    inv2 = visit(db_session, practice, p)
    b = claim_of(client, h, inv2)  # not sent yet

    def remit(ref, *items, scheme="Bonitas", expect=200):
        return post(
            client,
            h,
            "/claims/remittance",
            {
                "scheme": scheme,
                "reference": ref,
                "paid_on": local_day().isoformat(),
                "items": [{"claim_id": x["id"], "paid_cents": n} for x, n in items],
            },
            expect=expect,
        )

    assert inv2.number in remit("R1", (a, 50000), (b, 50000), expect=409)["detail"]
    assert db_session.query(Payment).count() == 0
    b = sent(client, h, inv2)
    remit("R1", (a, 50000), (b, 50000), scheme="GEMS", expect=422)
    remit("R1", (a, 100), (a, 100), expect=422)
    remit("R1", expect=422)
    assert [x["status"] for x in remit("R1", (a, 50000), (b, 20000))] == ["paid", "part_paid"]
    assert {p.reference for p in db_session.query(Payment)} == {"R1"}


def test_the_same_reference_twice_is_refused(client, db_session, practice, h):
    c = sent(client, h, visit(db_session, practice))
    pay(client, h, c, 20000, reference="EFT-9")
    assert "already" in pay(client, h, c, 20000, reference="eft-9 ", expect=409)["detail"]
    assert db_session.query(Payment).count() == 1


def test_the_payment_lands_on_the_day_the_scheme_paid(client, db_session, practice, h):
    c = sent(
        client,
        h,
        visit(db_session, practice, days_ago=9),
        sent_on=(local_day() - timedelta(days=8)).isoformat(),
    )
    day = local_day() - timedelta(days=2)
    body = {"scheme": "Bonitas", "reference": "R", "items": [{"claim_id": c["id"], "paid_cents": 50000}]}
    post(
        client,
        h,
        "/claims/remittance",
        {**body, "paid_on": (local_day() + timedelta(days=1)).isoformat()},
        expect=422,
    )
    post(client, h, "/claims/remittance", {**body, "paid_on": day.isoformat()})
    assert client.get("/reports/cash-up", params={"day": day.isoformat()}, headers=h["bill"]).json()[
        "by_method"
    ] == {"medical_aid": 50000}


def test_a_scheme_payment_taken_on_the_billing_page_moves_the_claim_too(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = sent(client, h, inv)
    out = post(
        client,
        h,
        f"/invoices/{inv.id}/payments",
        {"amount_cents": 30000, "method": "medical_aid", "reference": "E1"},
    )
    assert out["claim_status"] == "partially_paid" and claim_of(client, h, inv)["status"] == "part_paid"
    assert len(tasks(db_session, f"claim_short:{c['id']}")) == 1
    post(
        client,
        h,
        f"/invoices/{inv.id}/payments",
        {"amount_cents": 20000, "method": "medical_aid", "reference": "E2"},
    )
    assert claim_of(client, h, inv)["status"] == "paid"
    assert tasks(db_session, f"claim_short:{c['id']}") == []


def test_the_patient_pays_it_all_so_there_is_nothing_left_to_claim(client, db_session, practice, h):
    inv = visit(db_session, practice)
    sent(client, h, inv)
    post(client, h, f"/invoices/{inv.id}/payments", {"amount_cents": 50000, "method": "cash"}, who="desk")
    assert claim_of(client, h, inv)["status"] == "closed"


def test_two_people_enter_the_same_payment_together(own_db):  # noqa: F811
    from app.models import Tariff

    with own_db() as db:
        practice = make_practice(db)
        practice.bhf_practice_number = "1234567"
        make_staff(db, practice, "doc@a.test", Role.doctor).hpcsa_number = "MP1"
        bill = make_staff(db, practice, "bill@a.test", Role.billing_admin)
        db.add(Tariff(practice_id=practice.id, code="0190", description="GP", amount_cents=50000))
        db.commit()
        claim = claims.ensure_claim(db, visit(db, practice))
        claims.mark_sent(db, claim, bill, via=None, reference=None, sent_on=None)
        db.commit()
        claim_id, user_id = claim.id, bill.id
    results, start = [], threading.Barrier(3)

    def enter():
        with own_db() as db:
            user = db.get(StaffUser, user_id)
            start.wait()
            try:
                claims.remittance(
                    db,
                    user,
                    scheme="Bonitas",
                    reference="R1",
                    paid_on=local_day(),
                    items=[(claim_id, 20000, "")],
                )
                db.commit()
                results.append("ok")
            except HTTPException as e:
                db.rollback()
                results.append(e.status_code)

    threads = [threading.Thread(target=enter) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(map(str, results)) == ["409", "409", "ok"]
    with own_db() as db:
        assert db.query(Payment).count() == 1 and db.query(Claim).one().status == "part_paid"


def test_receipts(client, db_session, practice, h, sarah):
    db_session.get(Practice, practice.id).address = "12 Church Street"
    db_session.commit()
    inv = visit(db_session, practice, sarah.patient, diagnoses=("J45.9",))
    post(client, h, f"/invoices/{inv.id}/approve")
    p = post(
        client,
        h,
        f"/invoices/{inv.id}/payments",
        {"amount_cents": 12345, "method": "card", "reference": "SLIP 4"},
        who="desk",
    )["payments"][0]
    r = client.get(f"/payments/{p['id']}/receipt", headers=h["desk"])
    assert r.status_code == 200
    out = r.json()
    assert (out["amount_cents"], out["method"], out["reference"]) == (12345, "card", "SLIP 4")
    assert out["practice"]["name"] == "Practice A" and out["practice"]["address"] == "12 Church Street"
    assert out["practice"]["bhf_practice_number"] == "1234567"
    assert out["number"] and out["invoice_number"] == inv.number and out["patient_name"] == "Sarah Example"
    assert "J45" not in r.text  # nothing about why they came
    assert client.get(f"/portal/payments/{p['id']}/receipt", headers=sarah.headers).json() == out
    assert client.get(f"/payments/{p['id']}/receipt", headers=h["nurse"]).status_code == 403


def test_a_receipt_is_only_for_the_account_holder_and_this_practice(client, db_session, practice, h, sarah):
    child = make_patient(db_session, practice, first_name="Lily", guardian_patient_id=sarah.patient.id)
    stranger = make_patient(db_session, practice, first_name="Maria")
    ids = []
    for who in (child, stranger):
        inv = visit(db_session, practice, who)
        post(client, h, f"/invoices/{inv.id}/approve")
        ids.append(
            post(client, h, f"/invoices/{inv.id}/payments", {"amount_cents": 100, "method": "cash"})[
                "payments"
            ][0]["id"]
        )
    assert client.get(f"/portal/payments/{ids[0]}/receipt", headers=sarah.headers).status_code == 200
    assert client.get(f"/portal/payments/{ids[1]}/receipt", headers=sarah.headers).status_code == 404
    other = make_practice(db_session, "B")
    make_staff(db_session, other, "bill@b.test", Role.billing_admin)
    assert client.get(f"/payments/{ids[0]}/receipt", headers=login(client, "bill@b.test")).status_code == 404
