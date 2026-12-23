"""Claims that need chasing come back by themselves, and leave the task list once they move on."""

from datetime import datetime, timedelta, timezone

import pytest

from app.claims import follow_up_claims, local_day
from app.models import InvoiceStatus, Role, StaffDevice, StaffUser

from .claims_kit import answer, claim_of, pay, post, sent, tasks, team, visit
from .conftest import make_practice, make_staff
from .test_messages import expo  # noqa: F401

DAY = timedelta(days=1)


@pytest.fixture()
def h(client, db_session, practice):
    return team(client, db_session, practice)


def run(db, days=0):
    return follow_up_claims(db, datetime.now(timezone.utc) + DAY * days)


def test_a_rejection_opens_a_task_that_says_what_to_do(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = sent(client, h, inv)
    c = answer(client, h, c, "rejected", category="diagnosis_code", reason="Code not accepted")
    (t,) = tasks(db_session, f"claim_fix:{c['id']}")
    assert t.priority == "high" and t.completion_criteria == c["advice"]
    assert "Never change" in c["advice"]
    sent(client, h, inv)
    assert tasks(db_session, f"claim_fix:{c['id']}") == []


def test_no_answer_after_fourteen_days(client, db_session, practice, h):
    c = sent(client, h, visit(db_session, practice))
    key = f"claim_chase:{c['id']}"
    assert run(db_session, 13) == 0 and tasks(db_session, key) == []
    assert run(db_session, 14) == 1 and run(db_session, 14) == 0
    (t,) = tasks(db_session, key)
    assert t.assigned_role == "billing_admin"
    answer(client, h, c, "accepted")
    assert tasks(db_session, key) == []


def test_changing_the_follow_up_date(client, db_session, practice, h):
    c = sent(client, h, visit(db_session, practice))
    url, key = f"/claims/{c['id']}", f"claim_chase:{c['id']}"
    today = local_day()
    r = client.patch(url, json={"follow_up_on": today.isoformat()}, headers=h["bill"])
    assert r.status_code == 200 and run(db_session) == 1
    # They said to phone again on Friday.
    r = client.patch(url, json={"follow_up_on": (today + DAY * 3).isoformat()}, headers=h["bill"])
    assert r.json()["follow_up_on"] == (today + DAY * 3).isoformat()
    assert tasks(db_session, key) == [] and run(db_session, 2) == 0 and run(db_session, 3) == 1
    assert (
        client.patch(url, json={"follow_up_on": (today - DAY).isoformat()}, headers=h["bill"]).status_code
        == 422
    )
    pay(client, h, c, 50000)
    r = client.patch(url, json={"follow_up_on": (today + DAY).isoformat()}, headers=h["bill"])
    assert r.status_code == 409


def test_a_chase_task_finished_by_hand_does_not_come_straight_back(client, db_session, practice, h):
    c = sent(client, h, visit(db_session, practice))
    client.patch(f"/claims/{c['id']}", json={"follow_up_on": local_day().isoformat()}, headers=h["bill"])
    run(db_session)
    (t,) = tasks(db_session, f"claim_chase:{c['id']}")
    post(client, h, f"/tasks/{t.id}/done", {"outcome": "Phoned them"})
    assert run(db_session) == 0
    # But the claim still has no answer, so it isn't forgotten either.
    assert run(db_session, 8) == 1


def test_a_claim_nobody_sent_is_urgent_in_the_last_month(client, db_session, practice, h, expo):  # noqa: F811
    bill = db_session.query(StaffUser).filter_by(email="bill@a.test").one()
    db_session.add(
        StaffDevice(practice_id=practice.id, staff_id=bill.id, push_token="ExponentPushToken[bill]")
    )
    db_session.commit()
    inv = visit(db_session, practice, days_ago=100)
    visit(db_session, practice, days_ago=20)
    assert run(db_session) == 1 and run(db_session) == 0
    c = claim_of(client, h, inv)
    (t,) = tasks(db_session, f"claim_deadline:{c['id']}")
    assert t.priority == "urgent" and t.assigned_role == "billing_admin"
    assert len(expo.sent) == 1 and "Sarah" not in str(expo.sent) and "R 500" not in str(expo.sent)
    sent(client, h, inv, sent_on=local_day().isoformat())
    assert tasks(db_session, f"claim_deadline:{c['id']}") == []


def test_very_old_unsent_invoices_do_not_flood_the_queue(client, db_session, practice, h):
    from app.models import Task

    for n in (200, 400):
        visit(db_session, practice, days_ago=n, diagnoses=()).status = InvoiceStatus.approved
    db_session.commit()
    run(db_session)
    assert db_session.query(Task).count() == 0
    assert len(client.get("/claims?status=attention", headers=h["bill"]).json()) == 2  # still listed


def test_the_owner_gets_the_tasks(client, db_session, practice, h):
    inv = visit(db_session, practice)
    c = claim_of(client, h, inv)
    url = f"/claims/{c['id']}"
    bill = db_session.query(StaffUser).filter_by(email="bill@a.test").one()
    doc = db_session.query(StaffUser).filter_by(email="doc@a.test").one()
    outsider = make_staff(db_session, make_practice(db_session, "B"), "x@b.test", Role.billing_admin)
    assert client.patch(url, json={"owner_id": doc.id}, headers=h["bill"]).status_code == 422
    assert client.patch(url, json={"owner_id": outsider.id}, headers=h["bill"]).status_code == 404
    r = client.patch(url, json={"owner_id": bill.id}, headers=h["mgr"])
    assert r.json()["owner_name"] == "bill@a.test"
    c = sent(client, h, inv)
    answer(client, h, c, "rejected", category="duplicate")
    (t,) = tasks(db_session, f"claim_fix:{c['id']}")
    assert t.assigned_to_id == bill.id
    assert len(client.get("/claims?mine=true", headers=h["bill"]).json()) == 1
    assert client.get("/claims?mine=true", headers=h["mgr"]).json() == []


def test_claims_centre_lists_and_totals(client, db_session, practice, h):
    from .claims_kit import make_patient

    ready = visit(db_session, practice)
    waiting = visit(
        db_session, practice, make_patient(db_session, practice, first_name="Maria", last_name="Fourie")
    )
    short = visit(db_session, practice, make_patient(db_session, practice, first_name="Joseph"))
    late = visit(db_session, practice, make_patient(db_session, practice, first_name="Thabo"), days_ago=110)
    sent(client, h, waiting, reference="FIND-ME")
    c = sent(client, h, short)
    pay(client, h, c, 20000)

    def numbers(query=""):
        r = client.get(f"/claims{query}", headers=h["desk"])
        assert r.status_code == 200, r.text
        return {x["invoice_number"] for x in r.json()}

    assert numbers() == {i.number for i in (ready, waiting, short, late)}
    assert numbers("?status=to_send") == {ready.number, late.number}
    assert numbers("?status=waiting") == numbers("?status=submitted") == {waiting.number}
    assert numbers("?status=attention") == {short.number, late.number}
    assert (
        numbers("?q=maria%20fou")
        == numbers("?q=find-me")
        == numbers(f"?q={waiting.number}")
        == {waiting.number}
    )
    assert client.get("/claims?status=nonsense", headers=h["desk"]).status_code == 422
    s = client.get("/claims/summary", headers=h["desk"]).json()
    assert s["to_send"] == {"count": 2, "cents": 100000} and s["waiting"] == {"count": 1, "cents": 50000}
    assert s["accepted"] == {"count": 0, "cents": 0} and s["rejected"] == {"count": 1, "cents": 30000}
    assert s["attention"] == 2


def test_how_to_claim_from_a_scheme(client, db_session, practice, h):
    c = claim_of(client, h, visit(db_session, practice))
    assert c["how_to_claim"] == ""
    body = {"scheme": "Bonitas", "how_to_claim": "Use the provider website."}
    assert client.put("/scheme-rules/claiming", json=body, headers=h["desk"]).status_code == 403
    for text in ("Use the provider website.", "Email it to claims."):
        r = client.put("/scheme-rules/claiming", json={**body, "how_to_claim": text}, headers=h["bill"])
        assert r.status_code == 200, r.text
        assert client.get(f"/claims/{c['id']}", headers=h["desk"]).json()["how_to_claim"] == text


def test_the_visit_history_shows_the_claim_steps(client, db_session, practice, h):
    from app.models import Consultation

    inv = visit(db_session, practice)
    c = sent(client, h, inv)
    answer(client, h, c, "rejected", category="other", reason="Secret reason")
    appt = db_session.get(Consultation, inv.consultation_id).appointment_id
    r = client.get(f"/appointments/{appt}/activity", headers=h["desk"])
    said = [a["what"] for a in r.json()]
    assert "Claim marked as sent to the medical aid" in said and "Medical aid rejected the claim" in said
    assert "Secret" not in r.text
