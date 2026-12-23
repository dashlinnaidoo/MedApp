# ruff: noqa: F811
"""Messages that go out by themselves after a visit, each once and only during the day."""

from datetime import timedelta

import pytest

from app import followups
from app.claims import local_day
from app.models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Consultation,
    Invoice,
    OutboundMessage,
    RepeatRequest,
    Task,
)
from app.services import new_reference

from .checkout_kit import approved, change, h, pay, signed  # noqa: F401
from .claims_kit import answer, claim_of, post
from .test_booking import at
from .test_messages import expo  # noqa: F401

TODAY = local_day()
NOON = at(12, day=TODAY)


def sent(db, kind):
    db.expire_all()
    rows = db.query(OutboundMessage).order_by(OutboundMessage.created_at)
    return [m for m in rows if (m.data or {}).get("type") == kind]


def run(db, now=NOON):
    followups.run(db, now)


def booking(db, h, starts, status=AppointmentStatus.booked, patient=None, **kw):
    a = Appointment(
        practice_id=h["practice"].id,
        patient_id=patient or h["sarah_id"],
        practitioner_id=h["doc_id"],
        starts_at=starts,
        status=status,
        source=BookingSource.reception,
        reference=new_reference(),
        **kw,
    )
    db.add(a)
    db.commit()
    return a


def due_visit(client, h, db, days=10, **kw):
    """Seen a month ago; the follow-up is due in ``days``."""
    c = signed(client, h, appointment=False, bill_to="no_charge", **kw)
    change(db, c, signed_at=NOON - timedelta(days=30), follow_up_due=TODAY + timedelta(days=days))
    return c


# --- follow-ups -------------------------------------------------------------------


def test_one_invitation_when_the_follow_up_is_near(client, h, db_session):
    c = due_visit(client, h, db_session, 15)
    run(db_session)
    assert sent(db_session, "follow_up") == []
    change(db_session, c, follow_up_due=TODAY + timedelta(days=14))
    run(db_session)
    run(db_session, NOON + timedelta(hours=1))
    run(db_session, NOON + timedelta(days=3))
    [m] = sent(db_session, "follow_up")
    assert m.data["consultation_id"] == c["id"] and m.patient_id == h["sarah_id"]
    assert f"/portal?followup={c['id']}" in m.body
    assert "hypertension" not in m.body.lower() and "Amlodipine" not in m.body


def test_no_invitation_when_something_is_booked_or_they_were_here(client, h, db_session):
    due_visit(client, h, db_session)
    a = booking(db_session, h, NOON + timedelta(days=9))
    run(db_session)
    assert sent(db_session, "follow_up") == []
    a.status = AppointmentStatus.cancelled
    db_session.commit()
    came = booking(db_session, h, NOON - timedelta(days=5), AppointmentStatus.completed)
    run(db_session)
    assert sent(db_session, "follow_up") == []
    db_session.delete(came)
    db_session.commit()
    run(db_session)
    assert len(sent(db_session, "follow_up")) == 1


def test_a_repeat_prescription_is_not_a_visit(client, h, db_session):
    due_visit(client, h, db_session)
    new = signed(client, h, appointment=False, bill_to="no_charge")
    db_session.add(
        RepeatRequest(
            practice_id=h["practice"].id,
            patient_id=h["sarah_id"],
            requested_by_id=h["sarah_id"],
            consultation_id=new["id"],
            prescription={},
            status="approved",
            new_consultation_id=new["id"],
        )
    )
    db_session.commit()
    run(db_session)
    assert len(sent(db_session, "follow_up")) == 1


def test_an_unsigned_or_long_gone_follow_up(client, h, db_session):
    due_visit(client, h, db_session, -60)
    c = client.post("/consultations", json={"patient_id": h["peter_id"]}, headers=h["doc"]).json()
    change(db_session, c, follow_up_due=TODAY)
    run(db_session)
    assert sent(db_session, "follow_up") == []


# --- missed visits -------------------------------------------------------------------


def test_one_message_two_hours_after_a_missed_visit(h, db_session):
    a = booking(
        db_session,
        h,
        NOON - timedelta(minutes=119),
        AppointmentStatus.no_show,
        created_at=NOON - timedelta(days=9),
    )
    run(db_session)
    assert sent(db_session, "missed_visit") == []
    run(db_session, NOON + timedelta(minutes=1))
    run(db_session, NOON + timedelta(hours=1))
    [m] = sent(db_session, "missed_visit")
    assert m.data["appointment_id"] == a.id and f"/portal?rebook={a.id}" in m.body


def test_missed_but_booked_again_or_moved(h, db_session):
    booking(
        db_session,
        h,
        NOON - timedelta(hours=3),
        AppointmentStatus.no_show,
        created_at=NOON - timedelta(days=9),
    )
    again = booking(db_session, h, NOON + timedelta(days=1), created_at=NOON - timedelta(hours=1))
    run(db_session)
    assert sent(db_session, "missed_visit") == []
    again.created_at = NOON - timedelta(days=9)  # an old booking for something else
    db_session.commit()
    run(db_session)
    assert len(sent(db_session, "missed_visit")) == 1


def test_old_missed_visits_and_visits_that_happened(h, db_session):
    old = {"created_at": NOON - timedelta(days=30)}
    booking(db_session, h, NOON - timedelta(days=4), AppointmentStatus.no_show, **old)
    booking(db_session, h, NOON - timedelta(hours=3), AppointmentStatus.completed, **old)
    booking(db_session, h, NOON - timedelta(hours=3), AppointmentStatus.booked, **old)
    run(db_session)
    assert sent(db_session, "missed_visit") == []


# --- accounts -------------------------------------------------------------------------


def account(client, h, db, days_ago, **kw):
    c = signed(client, h, **{"bill_to": "private", **kw})
    inv = approved(client, h, c)
    row = db.get(Invoice, inv["id"])
    row.approved_at = NOON - timedelta(days=days_ago)
    db.commit()
    return inv


def test_reminders_at_30_60_and_90_days_then_a_task(client, h, db_session):
    inv = account(client, h, db_session, 29)
    key = f"account:{inv['id']}"

    def on_day(n):
        run(db_session, NOON + timedelta(days=n - 29))
        return len(sent(db_session, "account"))

    assert [on_day(n) for n in (29, 30, 30, 45, 60, 61, 89)] == [0, 1, 1, 1, 2, 2, 2]
    assert db_session.query(Task).filter_by(dedupe_key=key).count() == 0
    assert [on_day(n) for n in (90, 91, 200)] == [3, 3, 3]
    [t] = db_session.query(Task).filter_by(dedupe_key=key).all()
    assert (t.kind, t.assigned_role, t.invoice_id) == ("collect_payment", "billing_admin", inv["id"])
    for m in sent(db_session, "account"):
        assert not any(ch.isdigit() for ch in m.body)
    # Paid: the task closes by itself and nothing more goes out.
    pay(client, h, inv, 50000)
    assert on_day(201) == 3
    db_session.expire_all()
    assert db_session.query(Task).filter_by(dedupe_key=key).one().status == "done"


def test_nothing_after_paying_today_or_in_full(client, h, db_session):
    account_ = account(client, h, db_session, 40)
    pay(client, h, account_, 10000)
    paid = db_session.get(Invoice, account_["id"]).payments[0]
    paid.received_at = NOON - timedelta(hours=1)
    db_session.commit()
    run(db_session)
    assert sent(db_session, "account") == []
    run(db_session, NOON + timedelta(days=1))
    assert len(sent(db_session, "account")) == 1


def test_never_for_what_a_medical_aid_may_still_pay(client, h, db_session):
    inv = account(client, h, db_session, 95, bill_to="medical_aid")
    run(db_session)
    client.post(f"/patients/{h['sarah_id']}/medical-aid/verify", json={"verified": True}, headers=h["desk"])
    claim = claim_of(client, h, db_session.get(Invoice, inv["id"]))
    post(client, h, f"/claims/{claim['id']}/sent", {"via": "website", "reference": "S-1"})
    run(db_session)
    answer(client, h, claim, "rejected", category="benefits_exhausted")
    run(db_session)
    assert sent(db_session, "account") == []
    assert db_session.query(Task).filter_by(dedupe_key=f"account:{inv['id']}").count() == 0
    # From the day the practice bills the patient, they have the usual thirty days.
    post(client, h, f"/claims/{claim['id']}/settle", {"outcome": "patient_owes"})
    run(db_session, at(12, day=TODAY + timedelta(days=29)))
    assert sent(db_session, "account") == []
    run(db_session, at(12, day=TODAY + timedelta(days=31)))
    assert len(sent(db_session, "account")) == 1


def test_one_message_for_several_accounts(client, h, db_session):
    account(client, h, db_session, 35)
    account(client, h, db_session, 65)
    run(db_session)
    [m] = sent(db_session, "account")
    assert m.patient_id == h["sarah_id"]
    run(db_session)
    assert len(sent(db_session, "account")) == 1


def test_a_voided_account(client, h, db_session):
    inv = account(client, h, db_session, 95)
    client.post(f"/invoices/{inv['id']}/void", headers=h["bill"])
    run(db_session)
    assert sent(db_session, "account") == []


def test_a_childs_account_goes_to_the_parent(client, h, db_session):
    c = signed(client, h, h["lily_id"], bill_to="private")
    inv = approved(client, h, c)
    db_session.get(Invoice, inv["id"]).approved_at = NOON - timedelta(days=31)
    db_session.commit()
    run(db_session)
    assert [m.patient_id for m in sent(db_session, "account")] == [h["sarah_id"]]


# --- when and whether -------------------------------------------------------------------


def everything(client, h, db):
    due_visit(client, h, db)
    booking(
        db,
        h,
        NOON - timedelta(hours=16),
        AppointmentStatus.no_show,
        patient=h["peter_id"],
        created_at=NOON - timedelta(days=9),
    )
    account(client, h, db, 95)
    # That visit was long before the one whose follow-up is due.
    before = NOON - timedelta(days=95)
    for c in db.query(Consultation).filter(Consultation.follow_up_due.is_(None)):
        c.signed_at = before
    for a in db.query(Appointment).filter_by(patient_id=h["sarah_id"]):
        a.starts_at = before
    db.commit()


KINDS = ("follow_up", "missed_visit", "account")


@pytest.mark.parametrize("hour,goes", [(7, False), (8, True), (17, True), (18, False), (23, False)])
def test_only_during_the_day(client, h, db_session, hour, goes):
    everything(client, h, db_session)
    run(db_session, at(hour, 59, day=TODAY))
    assert [len(sent(db_session, k)) for k in KINDS] == [1 if goes else 0] * 3
    # Work for the practice doesn't wait for office hours.
    assert db_session.query(Task).filter_by(kind="collect_payment").count() == 1


@pytest.mark.parametrize(
    "switch,kind",
    [
        ("follow_up_invites", "follow_up"),
        ("missed_visit_messages", "missed_visit"),
        ("account_reminders", "account"),
    ],
)
def test_the_manager_turns_one_off(client, h, db_session, switch, kind):
    assert client.get("/practice/messages", headers=h["mgr"]).json() == {
        "follow_up_invites": True,
        "missed_visit_messages": True,
        "account_reminders": True,
    }
    body = {
        "follow_up_invites": True,
        "missed_visit_messages": True,
        "account_reminders": True,
        switch: False,
    }
    for who in ("desk", "doc", "bill"):
        assert client.put("/practice/messages", json=body, headers=h[who]).status_code == 403
    assert client.put("/practice/messages", json=body, headers=h["mgr"]).json() == body
    everything(client, h, db_session)
    run(db_session)
    assert {k: len(sent(db_session, k)) for k in KINDS} == {k: int(k != kind) for k in KINDS}


def test_the_phone_gets_it_too(client, h, db_session, expo):
    client.post("/portal/devices", json={"push_token": "ExponentPushToken[s]"}, headers=h["sarah"])
    due_visit(client, h, db_session)
    run(db_session)
    [m] = [m for m in expo.sent if m["data"]["type"] == "follow_up"]
    assert m["data"]["type"] == "follow_up"


def test_a_request_the_doctor_only_ticked_off_comes_back(client, h, db_session):
    c = signed(client, h)
    req = client.post(
        "/portal/repeats", json={"visit_id": c["id"], "medicine": "Amlodipine 5mg"}, headers=h["sarah"]
    ).json()
    t = db_session.query(Task).filter_by(dedupe_key=f"repeat:{req['id']}").one()
    client.post(f"/tasks/{t.id}/done", json={"outcome": ""}, headers=h["doc"])
    run(db_session)
    assert db_session.query(Task).filter_by(dedupe_key=f"repeat:{req['id']}", status="open").count() == 1


def test_two_servers_at_once(h, db_session):
    """The mark is claimed before the message is written, so a second run finds nothing."""
    a = booking(
        db_session,
        h,
        NOON - timedelta(hours=3),
        AppointmentStatus.no_show,
        created_at=NOON - timedelta(days=9),
    )
    assert followups.claim(db_session, a, Appointment.missed_message_sent_at, None, NOON) is True
    assert followups.claim(db_session, a, Appointment.missed_message_sent_at, None, NOON) is False
