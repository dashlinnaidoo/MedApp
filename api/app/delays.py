"""Tell patients once when their doctor is running late, before they leave home."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .models import Appointment, ContactChannel, Practice, Role, StaffUser
from .notifications import notify_patient
from .scheduling import UPCOMING, must_move
from .services import WAITING, day_bounds, local_when, minutes_left

LATE = 20  # minutes; less than this isn't worth a message
AHEAD = timedelta(hours=2)
# Someone this late for their own visit probably isn't coming, so the doctor won't wait for them.
GIVEN_UP = timedelta(minutes=15)


def expected_delays(db: Session, doctor: StaffUser, now: datetime) -> list[tuple[Appointment, int]]:
    """Minutes late for each of the doctor's patients who still has to come today, in order."""
    start, end = day_bounds(now)
    rest = [
        a
        for a in db.scalars(
            select(Appointment)
            .where(
                Appointment.practitioner_id == doctor.id,
                Appointment.starts_at >= start,
                Appointment.starts_at <= end,
                Appointment.status.in_((*WAITING, *UPCOMING)),
            )
            .order_by(Appointment.starts_at, Appointment.checked_in_at)
        )
        if a.status in WAITING or a.starts_at > now - GIVEN_UP
    ]
    free_at = now + timedelta(minutes=minutes_left(db, doctor.id, now))
    out = []
    for a in rest:
        begins = max(free_at, a.starts_at)
        if a.status in UPCOMING:
            out.append((a, int((begins - a.starts_at).total_seconds() // 60)))
        free_at = begins + timedelta(minutes=a.duration_minutes)
    return out


def _claim(db: Session, appt: Appointment, now: datetime) -> bool:
    """Two servers at once still send one message."""
    done = db.execute(
        update(Appointment)
        .where(
            Appointment.id == appt.id,
            Appointment.delay_notified_at.is_(None),
            Appointment.status.in_(UPCOMING),
        )
        .values(delay_notified_at=now)
        .execution_options(synchronize_session=False)
    )
    return done.rowcount == 1


def run(db: Session, now: datetime | None = None) -> int:
    """Timed job. Each visit gets at most one message, however long the doctor stays late."""
    now = now or datetime.now(timezone.utc)
    sent = 0
    for practice_id in db.scalars(select(Practice.id)).all():
        for doctor in db.scalars(
            select(StaffUser).where(StaffUser.practice_id == practice_id, StaffUser.role == Role.doctor)
        ).all():
            for a, late in expected_delays(db, doctor, now):
                if late < LATE or not now < a.starts_at <= now + AHEAD or a.delay_notified_at:
                    continue
                # Nobody can phone or message these patients; reception tells them at the desk.
                if a.patient.contact_channel == ContactChannel.in_person or must_move(db, a):
                    continue
                if not _claim(db, a, now):
                    continue
                a.delay_notified_at = now
                notify_patient(
                    db,
                    a.patient,
                    "Running late",
                    f"{doctor.full_name} is running about {round(late / 5) * 5} minutes late today. "
                    f"Your visit on {local_when(a.starts_at)} still goes ahead, but it may start later. "
                    "Phone the practice if that doesn't suit you.",
                    {"type": "appointment", "appointment_id": a.id},
                )
                sent += 1
        db.commit()
    return sent
