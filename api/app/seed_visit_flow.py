"""Demo waiting times, a note for the nurse and a referral letter. Called by ``app.seed``; all made up."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .follow_up import due_date
from .models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Consultation,
    ConsultationStatus,
    Patient,
    Referral,
    StaffUser,
)
from .referral_letters import draft_letter
from .services import new_reference

S = AppointmentStatus
# Minutes from check-in until the nurse called, the vitals were done, the doctor called and it was over.
WAITS = ((6, 12, 21, 36), (11, 17, 34, 50), (4, 9, 15, 27), (18, 25, 47, 66))
STEPS = ("with_nurse_at", "ready_at", "with_doctor_at", "completed_at")
REACHED = {S.with_nurse: 1, S.ready_for_doctor: 2, S.with_doctor: 3, S.completed: 4}


def add(
    db: Session, practice_id: str, doctors: list[StaffUser], patients: list[Patient], waiting: Patient,
    arriving: Patient, referred: Patient, today: date
) -> None:
    tz = ZoneInfo(get_settings().practice_timezone)
    # Last week, so the waiting times page has something to show.
    past = [d for d in (today - timedelta(days=n) for n in range(1, 8)) if d.weekday() < 5]
    for i, day in enumerate(past):
        for j, hour in enumerate((8, 11)):
            when = datetime.combine(day, time(hour, 40), tzinfo=tz)
            db.add(
                Appointment(
                    practice_id=practice_id,
                    patient_id=patients[(i + j) % len(patients)].id,
                    practitioner_id=doctors[(i + j) % len(doctors)].id,
                    starts_at=when,
                    status=S.completed,
                    source=BookingSource.reception,
                    reference=new_reference(),
                    consultation_type="Chronic medication repeat",
                    duration_minutes=15,
                    checked_in_at=when - timedelta(minutes=10),
                )
            )
    db.flush()
    seen = db.scalars(
        select(Appointment)
        .where(Appointment.practice_id == practice_id, Appointment.checked_in_at.is_not(None))
        .order_by(Appointment.starts_at, Appointment.reference)
    )
    for i, a in enumerate(seen):
        for column, minutes in list(zip(STEPS, WAITS[i % len(WAITS)], strict=True))[: REACHED.get(a.status, 0)]:
            setattr(a, column, a.checked_in_at + timedelta(minutes=minutes))

    for patient, text in ((waiting, "Throat swab"), (arriving, "Fasting glucose, and room for his wheelchair")):
        for a in db.scalars(
            select(Appointment).where(
                Appointment.practice_id == practice_id,
                Appointment.patient_id == patient.id,
                Appointment.status.in_((S.booked, S.checked_in)),
            )
        ):
            a.nurse_prep = text

    signed = select(Consultation).where(
        Consultation.practice_id == practice_id, Consultation.status == ConsultationStatus.signed
    )
    for c in db.scalars(signed):
        c.follow_up_due = due_date(c.follow_up, c.signed_at.astimezone(tz).date())
    last = db.scalars(
        signed.where(Consultation.patient_id == referred.id).order_by(Consultation.signed_at.desc())
    ).first()
    reason = "Yearly lung function test for asthma."
    db.add(
        Referral(
            practice_id=practice_id,
            patient_id=referred.id,
            consultation_id=last.id,
            practitioner_id=last.practitioner_id,
            to_name="Dr Anika Rossouw",
            to_speciality="Physician",
            reason=reason,
            letter=draft_letter(db, last, "Dr Anika Rossouw", reason),
            status="issued",
            issued_at=last.signed_at,
            follow_up_on=today + timedelta(weeks=4),
        )
    )
    db.flush()
