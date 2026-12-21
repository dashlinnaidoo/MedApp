"""Shared business logic used by several routers."""

import secrets
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Appointment, AppointmentStatus, Patient, StaffUser

WAITING = (AppointmentStatus.checked_in, AppointmentStatus.with_nurse, AppointmentStatus.ready_for_doctor)
_REF_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I confusion


def new_reference() -> str:
    return "".join(secrets.choice(_REF_ALPHABET) for _ in range(6))


def find_duplicates(db: Session, practice_id: str, p) -> list[Patient]:
    """Possible duplicate profiles: same ID number, or same name + birth date."""
    conds = [
        (func.lower(Patient.first_name) == p.first_name.lower())
        & (func.lower(Patient.last_name) == p.last_name.lower())
        & (Patient.date_of_birth == p.date_of_birth)
    ]
    if p.id_number:
        conds.append(Patient.id_number == p.id_number)
    stmt = select(Patient).where(Patient.practice_id == practice_id, or_(*conds))
    return list(db.scalars(stmt))


def day_bounds(day: datetime) -> tuple[datetime, datetime]:
    """Start and end of the practice's local day, returned in UTC."""
    tz = ZoneInfo(get_settings().practice_timezone)
    local = (day if day.tzinfo else day.replace(tzinfo=timezone.utc)).astimezone(tz)
    start = datetime.combine(local.date(), time.min, tzinfo=tz)
    end = datetime.combine(local.date(), time.max, tzinfo=tz)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def waiting_queue(db: Session, practice_id: str) -> list[Appointment]:
    stmt = (
        select(Appointment)
        .where(Appointment.practice_id == practice_id, Appointment.status.in_(WAITING))
        .order_by(Appointment.checked_in_at)
    )
    return list(db.scalars(stmt))


def estimate_wait(queue: list[Appointment], appt: Appointment) -> int:
    """Rough estimate: sum of booked durations of everyone ahead."""
    ahead = 0
    for a in queue:
        if a.id == appt.id:
            break
        ahead += a.duration_minutes
    return ahead


def reserve_calendar(db: Session, doctor_id: str) -> None:
    """Make bookings for one doctor wait for each other until commit, so two
    people (or a double tap) can't both be given the same open slot. The write
    changes nothing; it takes the lock on PostgreSQL and SQLite alike."""
    db.execute(update(StaffUser).where(StaffUser.id == doctor_id)
               .values(full_name=StaffUser.full_name)
               .execution_options(synchronize_session=False))


def reserve_patient(db: Session, patient_id: str) -> None:
    """The same lock for one patient, so two taps can't book them in two places."""
    db.execute(update(Patient).where(Patient.id == patient_id).values(first_name=Patient.first_name)
               .execution_options(synchronize_session=False))


def ensure_number_free(db: Session, practice_id: str, mobile: str | None, message: str,
                       ignore_id: str | None = None) -> None:
    """A cellphone number is how a patient signs in, so only one main patient may
    have it. Dependants are reached through their main member's number."""
    if not mobile:
        return
    owner = db.scalar(select(Patient).where(
        Patient.practice_id == practice_id, Patient.mobile_number == mobile,
        Patient.guardian_patient_id.is_(None), Patient.id != (ignore_id or "")).limit(1))
    if owner is not None:
        from fastapi import HTTPException

        raise HTTPException(409, message.format(name=f"{owner.first_name} {owner.last_name}"))


def ensure_doctor_free(db: Session, doctor_id: str | None, appt: Appointment) -> None:
    """A doctor sees one patient at a time: refuse to put a second patient in
    with them until the first visit is signed (or sent back to the waiting room)."""
    if not doctor_id:
        return
    busy = db.scalars(select(Appointment).where(
        Appointment.practitioner_id == doctor_id,
        Appointment.status == AppointmentStatus.with_doctor,
        Appointment.id != appt.id,
    )).first()
    if busy is not None:
        from fastapi import HTTPException

        raise HTTPException(409, f"{busy.patient_name} is still with this doctor. Sign and finish that "
                                 "consultation first, or send them back to the waiting room.")


def local_when(dt: datetime) -> str:
    """Human-friendly appointment time in the practice's time zone."""
    tz = ZoneInfo(get_settings().practice_timezone)
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.astimezone(tz).strftime("%a %d %b at %H:%M")
