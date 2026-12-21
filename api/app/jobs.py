"""Background jobs. Run on a schedule (cron, a Windows scheduled task, or a
cloud scheduler), e.g. every 15 minutes:

    python -m app.jobs reminders
"""

import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .calendar import calendar_url
from .config import get_settings
from .db import SessionLocal
from .models import Appointment, AppointmentStatus
from .notifications import send_to_patient
from .scheduling import must_move
from .services import local_when


def send_reminders(db: Session, now: datetime | None = None) -> int:
    """Remind patients a week before and again a day before their appointment.

    Each reminder goes once. The week reminder is skipped when the booking was
    made less than two days ahead, since the day-before reminder follows soon.
    Both carry a link that adds the appointment to the phone's calendar.
    Bookings at a time the doctor has since closed get none: nobody should be told
    to come in. Reception sees them under "Bookings to move".
    """
    now = now or datetime.now(timezone.utc)
    upcoming = (AppointmentStatus.booked, AppointmentStatus.confirmed)
    sent = 0

    week = db.scalars(select(Appointment).where(
        Appointment.starts_at > now + timedelta(days=2),
        Appointment.starts_at <= now + timedelta(days=7),
        Appointment.status.in_(upcoming),
        Appointment.reminder_week_sent_at.is_(None),
    )).all()
    for a in week:
        if must_move(db, a):
            continue
        send_to_patient(db, a.patient, (
            f"Reminder: your appointment is next week, {local_when(a.starts_at)}. Ref {a.reference}. "
            f"Add it to your calendar: {calendar_url(a.id)} "
            "Please check your medical aid details in the app are up to date."))
        a.reminder_week_sent_at = now
        sent += 1

    day = db.scalars(select(Appointment).where(
        Appointment.starts_at > now,
        Appointment.starts_at <= now + timedelta(hours=24),
        Appointment.status.in_(upcoming),
        Appointment.reminder_sent_at.is_(None),
    )).all()
    tz = ZoneInfo(get_settings().practice_timezone)
    for a in day:
        if must_move(db, a):
            continue
        same_day = a.starts_at.astimezone(tz).date() == now.astimezone(tz).date()
        day_word = "today" if same_day else "tomorrow"
        send_to_patient(db, a.patient, (
            f"Reminder: your appointment is {day_word}, {local_when(a.starts_at)}. Ref {a.reference}. "
            "When you arrive, check in on the app or at reception. "
            f"Calendar: {calendar_url(a.id)} Reply or call the practice if you can't make it."))
        a.reminder_sent_at = now
        # A booking made for tomorrow doesn't need a week reminder later.
        a.reminder_week_sent_at = a.reminder_week_sent_at or now
        sent += 1
    db.commit()
    return sent


def main(argv: list[str]) -> None:
    if argv[1:] == ["reminders"]:
        with SessionLocal() as db:
            print(f"Sent {send_reminders(db)} reminders")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)
