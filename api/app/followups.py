"""What happens by itself after a visit: messages to patients, and tasks for work that is late.

Tasks open at any hour. Messages go out during the day only, each once: the row is
marked before the message is written, so two servers can't both send it. A message
says what to do, never why the patient came or how much they owe.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from . import audit, expected
from .billing import owed_now
from .checkout import full_name
from .config import get_settings
from .followup import booked_again, coming_visit, repeats, seen_since
from .models import (
    Appointment,
    AppointmentStatus,
    Claim,
    ClaimEvent,
    Consultation,
    ConsultationStatus,
    ExpectedResult,
    Invoice,
    InvoiceStatus,
    Patient,
    Practice,
    Referral,
    RepeatRequest,
    Task,
)
from .notifications import notify_patient
from .scheduling import local_day
from .sending import MESSAGES, within
from .services import day_bounds
from .tasks import OPEN, close_tasks, open_task

INVITE_BEFORE = timedelta(days=14)
# A follow-up this long past its day needs a person, not a message.
INVITE_UNTIL = timedelta(days=30)
MISSED_AFTER = timedelta(hours=2)
MISSED_UNTIL = timedelta(days=3)
REMIND_AT = (30, 60, 90)
ASK_AGAIN = timedelta(days=7)


def run(db: Session, now: datetime) -> int:
    done = 0
    daytime = within(now, *MESSAGES)
    for practice in db.scalars(select(Practice)).all():
        done += _late_results(db, practice.id, now)
        done += _late_referrals(db, practice.id, now)
        done += _unanswered_repeats(db, practice.id)
        done += _accounts_to_collect(db, practice.id, now)
        db.commit()
        if not daytime:
            continue
        if practice.send_follow_up_invites is not False:
            done += _invite(db, practice.id, now)
        if practice.send_missed_visit_messages is not False:
            done += _missed(db, practice.id, now)
        if practice.send_account_reminders is not False:
            done += _remind(db, practice.id, now)
        db.commit()
    return done


def claim(db: Session, row, column, before: datetime | None, now: datetime) -> bool:
    """Mark one message as sent. False when another run got there first."""
    model = type(row)
    same = column.is_(None) if before is None else column == before
    done = db.execute(
        update(model)
        .where(model.id == row.id, same)
        .values({column: now})
        .execution_options(synchronize_session=False)
    )
    return done.rowcount == 1


def _link(query: str) -> str:
    return f"{get_settings().public_web_url.rstrip('/')}/portal?{query}"


def _sent(db: Session, practice_id: str, entity: str, entity_id: str) -> None:
    audit.record(
        db, practice_id=practice_id, actor="system", action="message", entity=entity, entity_id=entity_id
    )


# --- messages to patients -----------------------------------------------------------


def _invite(db: Session, practice_id: str, now: datetime) -> int:
    today, sent = local_day(now), 0
    due = db.scalars(
        select(Consultation)
        .where(
            Consultation.practice_id == practice_id,
            Consultation.status == ConsultationStatus.signed,
            Consultation.follow_up_invited_at.is_(None),
            Consultation.follow_up_due.between(today - INVITE_UNTIL, today + INVITE_BEFORE),
            # On the day itself they are still here, and may be booking at reception.
            Consultation.signed_at < day_bounds(now)[0],
            Consultation.id.not_in(repeats()),
        )
        .order_by(Consultation.follow_up_due)
    ).all()
    for c in due:
        if coming_visit(db, c.patient_id, now) or seen_since(db, c):
            continue
        if not claim(db, c, Consultation.follow_up_invited_at, None, now):
            continue
        notify_patient(
            db,
            db.get(Patient, c.patient_id),
            "Time to book a follow-up",
            f"It is time to book your follow-up visit. Choose a time here: {_link(f'followup={c.id}')}",
            {"type": "follow_up", "consultation_id": c.id},
        )
        _sent(db, practice_id, "follow_up", c.id)
        sent += 1
    return sent


def _missed(db: Session, practice_id: str, now: datetime) -> int:
    sent = 0
    rows = db.scalars(
        select(Appointment).where(
            Appointment.practice_id == practice_id,
            Appointment.status == AppointmentStatus.no_show,
            Appointment.missed_message_sent_at.is_(None),
            Appointment.starts_at.between(now - MISSED_UNTIL, now - MISSED_AFTER),
        )
    ).all()
    for a in rows:
        if booked_again(db, a) or not claim(db, a, Appointment.missed_message_sent_at, None, now):
            continue
        notify_patient(
            db,
            a.patient,
            "Would you like another time?",
            "We missed you at your appointment. If you still need to come in, "
            f"choose another time here: {_link(f'rebook={a.id}')}",
            {"type": "missed_visit", "appointment_id": a.id},
        )
        _sent(db, practice_id, "appointment", a.id)
        sent += 1
    return sent


def _owed_since(db: Session, inv: Invoice) -> datetime:
    """The patient has their own thirty days from when the medical aid's part was settled."""
    settled = db.scalar(
        select(func.max(ClaimEvent.at))
        .join(Claim, Claim.id == ClaimEvent.claim_id)
        .where(Claim.invoice_id == inv.id, ClaimEvent.status.in_(("closed", "paid")))
    )
    start = inv.approved_at or inv.created_at
    return max(start, settled) if settled else start


def _stage(since: datetime, at: datetime | None) -> int:
    days = (local_day(at) - local_day(since)).days if at else 0
    return max((s for s in REMIND_AT if s <= days), default=0)


def _owing(db: Session, practice_id: str) -> list[Invoice]:
    rows = db.scalars(
        select(Invoice)
        .where(Invoice.practice_id == practice_id, Invoice.status == InvoiceStatus.approved)
        .order_by(Invoice.approved_at)
    )
    return [i for i in rows if owed_now(i) > 0]


def _remind(db: Session, practice_id: str, now: datetime) -> int:
    today, sent = local_day(now), 0
    by_holder: dict[str, list[Invoice]] = {}
    for inv in _owing(db, practice_id):
        by_holder.setdefault(inv.account_holder_id, []).append(inv)
    for holder_id, invoices in by_holder.items():
        if any(local_day(p.received_at) == today for i in invoices for p in i.payments):
            continue
        due = []
        for i in invoices:
            since = _owed_since(db, i)
            if _stage(since, now) > _stage(since, i.last_reminder_at):
                due.append(i)
        # One message, however many accounts are late.
        marked = [i for i in due if claim(db, i, Invoice.last_reminder_at, i.last_reminder_at, now)]
        if not marked:
            continue
        notify_patient(
            db,
            db.get(Patient, holder_id),
            "A reminder about your account",
            "There is an amount open on your account. Open Account in the practice app or website to "
            "see it. If something doesn't look right, please ask reception.",
            {"type": "account"},
        )
        for i in marked:
            _sent(db, practice_id, "invoice", i.id)
        sent += 1
    return sent


# --- work for the practice ------------------------------------------------------------


def _tasks(db: Session, practice_id: str, prefix: str) -> dict[str, list[Task]]:
    found: dict[str, list[Task]] = {}
    with_key = Task.dedupe_key.startswith(prefix, autoescape=True)
    for t in db.scalars(select(Task).where(Task.practice_id == practice_id, with_key)):
        found.setdefault(t.dedupe_key, []).append(t)
    return found


def _accounts_to_collect(db: Session, practice_id: str, now: datetime) -> int:
    owing = {f"account:{i.id}": i for i in _owing(db, practice_id)}
    before, done = _tasks(db, practice_id, "account:"), 0
    for key, inv in owing.items():
        if key in before or _stage(_owed_since(db, inv), now) < REMIND_AT[-1]:
            continue
        holder = db.get(Patient, inv.account_holder_id)
        open_task(
            db,
            practice_id,
            "collect_payment",
            f"Phone {full_name(holder)} about account {inv.number}",
            role="billing_admin",
            dedupe_key=key,
            detail="This account has been open for 90 days.",
            due_at=now + timedelta(days=2),
            patient_id=holder.id,
            invoice_id=inv.id,
            link="/billing",
        )
        done += 1
    for key, tasks in before.items():
        if key not in owing and any(t.status in OPEN for t in tasks):
            done += close_tasks(db, practice_id, key, outcome="Nothing is owed any more")
    return done


def _late_results(db: Session, practice_id: str, now: datetime) -> int:
    before, done = _tasks(db, practice_id, "expected_result:"), 0
    late = db.scalars(
        select(ExpectedResult).where(
            ExpectedResult.practice_id == practice_id,
            ExpectedResult.status == "waiting",
            ExpectedResult.due_on < local_day(now),
        )
    ).all()
    for e in late:
        # Ticked off without a result: ask again after a week. "Not needed" stays that way.
        if any(
            t.status in (*OPEN, "cancelled") or (t.completed_at and t.completed_at > now - ASK_AGAIN)
            for t in before.get(expected.key(e), [])
        ):
            continue
        open_task(
            db,
            practice_id,
            "expected_result",
            f"Find {full_name(db.get(Patient, e.patient_id))}'s result: {e.description}",
            role="nurse",
            dedupe_key=expected.key(e),
            detail=f"It was expected by {e.due_on.day} {e.due_on:%B %Y}. Ask the "
            + ("lab." if e.kind == "lab" else "radiology practice."),
            due_at=now + timedelta(days=1),
            patient_id=e.patient_id,
            related=("expected_result", e.id),
            link=f"/patients/{e.patient_id}#results",
        )
        done += 1
    return done


def _late_referrals(db: Session, practice_id: str, now: datetime) -> int:
    before, done = _tasks(db, practice_id, "referral:"), 0
    waiting = {
        f"referral:{r.id}": r
        for r in db.scalars(
            select(Referral).where(
                Referral.practice_id == practice_id,
                Referral.status == "issued",
                Referral.follow_up_on <= local_day(now),
            )
        )
    }
    for key, r in waiting.items():
        if key in before:
            continue
        # Reception phones. Who the patient was sent to, and why, stays with the clinicians.
        open_task(
            db,
            practice_id,
            "referral_check",
            f"Ask {full_name(db.get(Patient, r.patient_id))} if they have been to their referral",
            role="receptionist",
            dedupe_key=key,
            detail="If they haven't, ask if they need help to make the booking.",
            due_at=now + timedelta(days=2),
            patient_id=r.patient_id,
            related=("referral", r.id),
            link=f"/patients/{r.patient_id}",
        )
        done += 1
    for key, tasks in before.items():
        if key not in waiting and any(t.status in OPEN for t in tasks):
            done += close_tasks(db, practice_id, key, outcome="No longer needed")
    return done


def _unanswered_repeats(db: Session, practice_id: str) -> int:
    """A patient still waits for an answer, though the task was ticked off."""
    before, done = _tasks(db, practice_id, "repeat:"), 0
    for r in db.scalars(
        select(RepeatRequest).where(
            RepeatRequest.practice_id == practice_id, RepeatRequest.status == "requested"
        )
    ).all():
        tasks = before.get(f"repeat:{r.id}", [])
        if not tasks or any(t.status in OPEN for t in tasks):
            continue
        last = max(tasks, key=lambda t: t.created_at)
        open_task(
            db,
            practice_id,
            last.kind,
            last.title,
            role="doctor",
            dedupe_key=last.dedupe_key,
            detail="The patient hasn't been answered yet. Approve or decline the request.",
            due_at=last.due_at,
            patient_id=last.patient_id,
            related=("repeat_request", r.id),
            link=last.link,
        )
        done += 1
    return done
