"""Background jobs. Run on a schedule (cron, a Windows scheduled task, or a
cloud scheduler), e.g. every 15 minutes:

    python -m app.jobs reminders
"""

import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import SessionLocal
from .models import Appointment, AppointmentStatus
from .notifications import send_to_patient
from .services import local_when


def send_reminders(db: Session, now: datetime | None = None, hours_ahead: int = 24) -> int:
    """Remind patients about appointments in the next ``hours_ahead`` hours.
    Each appointment is reminded once."""
    now = now or datetime.now(timezone.utc)
    due = db.scalars(select(Appointment).where(
        Appointment.starts_at > now,
        Appointment.starts_at <= now + timedelta(hours=hours_ahead),
        Appointment.status.in_((AppointmentStatus.booked, AppointmentStatus.confirmed)),
        Appointment.reminder_sent_at.is_(None),
    )).all()
    for a in due:
        when = local_when(a.starts_at)
        send_to_patient(db, a.patient, f"Reminder: your appointment is {when}. Ref {a.reference}. "
                                       "Reply or call the practice if you can't make it.")
        a.reminder_sent_at = now
    db.commit()
    return len(due)


def main(argv: list[str]) -> None:
    if argv[1:] == ["reminders"]:
        with SessionLocal() as db:
            print(f"Sent {send_reminders(db)} reminders")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)
