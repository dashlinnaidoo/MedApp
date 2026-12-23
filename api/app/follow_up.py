"""The follow-up a doctor asks for: when it is, and reception's task to book it."""

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .clinical_summary import LENGTH, add_length
from .config import get_settings
from .models import Appointment, Consultation, Patient, Task
from .scheduling import UPCOMING, local_day
from .tasks import OPEN, close_tasks, open_task

VISIT_TYPE = "Follow-up"
NOTHING_TO_BOOK = ("", "none", "none needed", "only if not better")


def due_date(text: str, seen_on: date) -> date | None:
    """"In 2 weeks" is a day. Anything that isn't clearly a length of time is None, so a
    sentence with a number in it never becomes a date nobody meant."""
    m = LENGTH.fullmatch(text.strip().lower().removeprefix("in "))
    if m is None:
        return None
    due = int(m[1]), m[2]
    return None if due[1] == "year" and due[0] > 5 else add_length(seen_on, *due)


def _key(c: Consultation) -> str:
    return f"follow_up:{c.id}"


def _booked_already(db: Session, c: Consultation) -> bool:
    return db.scalar(
        select(Appointment.id)
        .where(
            Appointment.practice_id == c.practice_id,
            Appointment.patient_id == c.patient_id,
            func.lower(Appointment.consultation_type) == VISIT_TYPE.lower(),
            Appointment.starts_at > datetime.now(timezone.utc),
            Appointment.status.in_(UPCOMING),
        )
        .limit(1)
    ) is not None


def set_follow_up(db: Session, c: Consultation, actor: str) -> None:
    """The visit was signed, or its follow-up changed afterwards. The caller commits."""
    text = (c.follow_up or "").strip()
    due = due_date(text, local_day(c.signed_at or datetime.now(timezone.utc)))
    if due != c.follow_up_due:
        c.follow_up_invited_at = None  # the patient was asked to book for the old date
    c.follow_up_due = due
    # A changed follow-up is a new piece of work, also when the old one was already booked.
    close_tasks(db, c.practice_id, _key(c), outcome="The doctor changed the follow-up", actor=actor)
    if text.lower().rstrip(".") in NOTHING_TO_BOOK or _booked_already(db, c):
        return
    p = db.get(Patient, c.patient_id)
    tz = ZoneInfo(get_settings().practice_timezone)
    open_task(
        db,
        c.practice_id,
        "book_follow_up",
        f"Book a follow-up for {p.first_name} {p.last_name}",
        role="receptionist",
        dedupe_key=_key(c),
        detail=text,
        # From the morning it should have happened, it is overdue.
        due_at=datetime.combine(c.follow_up_due, time.min, tzinfo=tz) if c.follow_up_due else None,
        patient_id=c.patient_id,
        appointment_id=c.appointment_id,
        related=("consultation", c.id),
        link=f"/book?patient={c.patient_id}&type={VISIT_TYPE}",
        created_by=actor,
    )


def follow_up_booked(db: Session, appt: Appointment) -> None:
    """Somebody booked a follow-up visit, so reception doesn't have to any more."""
    if appt.consultation_type.lower() != VISIT_TYPE.lower():
        return
    for key in db.scalars(
        select(Task.dedupe_key).where(
            Task.practice_id == appt.practice_id,
            Task.patient_id == appt.patient_id,
            Task.kind == "book_follow_up",
            Task.status.in_(OPEN),
            Task.dedupe_key.startswith("follow_up:"),
        )
    ).all():
        close_tasks(db, appt.practice_id, key, outcome="The follow-up is booked")
