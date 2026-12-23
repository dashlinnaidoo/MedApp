"""How a visit moves through the practice: arrived, nurse, ready, doctor, finished.

Every change of status goes through ``stamp``, so the time of each step is kept
in one place. The first time counts: a patient who is sent back to the waiting
room and called again still waited from when they arrived.
"""

from datetime import datetime, timezone

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from .models import Appointment, AppointmentStatus
from .notifications import notify_staff
from .tasks import staff_in_role

S = AppointmentStatus
# In the order they happen.
STEPS = (
    (S.checked_in, "checked_in_at"),
    (S.with_nurse, "with_nurse_at"),
    (S.ready_for_doctor, "ready_at"),
    (S.with_doctor, "with_doctor_at"),
    (S.completed, "completed_at"),
)
ARRIVING = (S.booked, S.confirmed, S.no_show)


def stamp(appt: Appointment, status: AppointmentStatus, now: datetime | None = None) -> None:
    """Move the visit to this step and note the time, unless it was here before or is
    already past it. The caller commits."""
    appt.status = status
    if status in (S.booked, S.confirmed):
        # A check-in by mistake is undone: the patient isn't here, so nobody is waiting.
        for _, column in STEPS:
            setattr(appt, column, None)
        return
    columns = [column for _, column in STEPS]
    column = dict(STEPS).get(status)
    if column and all(getattr(appt, later) is None for later in columns[columns.index(column):]):
        setattr(appt, column, now or datetime.now(timezone.utc))


def check_in(db: Session, appt: Appointment, now: datetime | None = None) -> bool:
    """The patient has arrived. False means they were already checked in, so two taps
    count once. The caller writes the audit log and commits."""
    db.flush()
    now = now or datetime.now(timezone.utc)
    first = db.execute(
        update(Appointment)
        .where(Appointment.id == appt.id, Appointment.status.in_(ARRIVING))
        .values(status=S.checked_in, checked_in_at=func.coalesce(Appointment.checked_in_at, now))
        .execution_options(synchronize_session=False)
    )
    db.refresh(appt)
    if first.rowcount != 1:
        return False
    tell_nurses(db, appt)
    return True


def tell_nurses(db: Session, appt: Appointment) -> None:
    """Somebody wrote down what to have ready for this patient, and they are here."""
    if appt.nurse_prep:
        notify_staff(
            db,
            staff_in_role(db, appt.practice_id, "nurse"),
            "Patient to prepare",
            "A patient who needs something prepared has arrived. Open today's patients to see it.",
            {"type": "queue"},
        )
