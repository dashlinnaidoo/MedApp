"""Patients confirming and moving their own bookings."""

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.orm import Session

from . import audit, waitlist
from .calendar import calendar_url
from .models import Appointment, AppointmentStatus, Role, StaffUser
from .notifications import notify_patient
from .scheduling import UPCOMING, is_open, other_visit
from .services import local_when, reserve_calendar, reserve_patient
from .tasks import close_for_visit


def confirm(db: Session, appt: Appointment, actor: str) -> bool:
    """The patient is coming. False means they had already said so. The caller commits."""
    first = db.execute(
        update(Appointment)
        .where(Appointment.id == appt.id, Appointment.status == AppointmentStatus.booked)
        .values(status=AppointmentStatus.confirmed, confirmed_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session=False)
    )
    db.refresh(appt)
    if first.rowcount == 1:
        audit.record(
            db,
            practice_id=appt.practice_id,
            actor=actor,
            action="confirm",
            entity="appointment",
            entity_id=appt.id,
        )
        return True
    if appt.status != AppointmentStatus.confirmed:
        raise HTTPException(409, "This visit can no longer be confirmed online")
    return False


def move(
    db: Session, appt: Appointment, starts_at: datetime, practitioner_id: str | None, actor: str
) -> Appointment:
    """Give the same booking an open time. It keeps its code, forms and history; its
    reminders and confirmation start again. When the time is gone nothing changes.
    The caller commits."""
    new_doctor = practitioner_id or appt.practitioner_id
    doctor = db.get(StaffUser, new_doctor) if new_doctor else None
    if doctor is None or doctor.practice_id != appt.practice_id or doctor.role != Role.doctor:
        raise HTTPException(404, "Doctor not found")
    # Both calendars, always in the same order, so two moves can't wait for each other.
    for doctor_id in sorted({d for d in (appt.practitioner_id, new_doctor) if d}):
        reserve_calendar(db, doctor_id)
    reserve_patient(db, appt.patient_id)
    db.refresh(appt)

    old_start, old_doctor = appt.starts_at, appt.practitioner_id
    if appt.status not in UPCOMING or old_start <= datetime.now(timezone.utc):
        raise HTTPException(409, "This visit can no longer be moved online. Please phone the practice.")
    if (old_start, old_doctor) == (starts_at.astimezone(timezone.utc), new_doctor):
        return appt  # a second tap
    if not is_open(db, appt.practice_id, new_doctor, starts_at, appt.duration_minutes, ignore_id=appt.id):
        raise HTTPException(
            409,
            f"That time is no longer available. You are still booked for {local_when(old_start)}. "
            "Please pick another time.",
        )
    clash = other_visit(db, appt.patient_id, starts_at, appt.duration_minutes, ignore_id=appt.id)
    if clash is not None:
        raise HTTPException(
            409,
            f"{clash.patient_name} already has a visit on {local_when(clash.starts_at)}. "
            "Please pick another time.",
        )
    appt.starts_at, appt.practitioner_id = starts_at.astimezone(timezone.utc), new_doctor
    appt.practitioner = doctor
    appt.status, appt.confirmed_at = AppointmentStatus.booked, None
    appt.reminder_sent_at = appt.reminder_week_sent_at = None
    appt.delay_notified_at = appt.missed_message_sent_at = None
    audit.record(
        db,
        practice_id=appt.practice_id,
        actor=actor,
        action="move",
        entity="appointment",
        entity_id=appt.id,
        detail={
            "from": old_start.isoformat(),
            "to": appt.starts_at.isoformat(),
            "from_practitioner": old_doctor,
            "to_practitioner": new_doctor,
        },
    )
    close_for_visit(db, appt, "The booking was moved", actor)
    notify_patient(
        db,
        appt.patient,
        "Appointment moved",
        f"Your appointment is now {local_when(appt.starts_at)}. Your code is still {appt.reference}. "
        f"Add it to your calendar: {calendar_url(appt.id)}",
        {"type": "appointment", "appointment_id": appt.id},
    )
    db.flush()
    if old_doctor:
        waitlist.offer_slot(db, old_doctor, old_start, appt.duration_minutes, not_to=appt.patient_id)
    return appt
