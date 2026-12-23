"""What still has to happen after a visit, and what counts as having happened."""

from datetime import date, datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import visit_types
from .models import (
    Appointment,
    AppointmentStatus,
    Consultation,
    ConsultationStatus,
    RepeatRequest,
    StaffUser,
    VisitType,
)
from .scheduling import INACTIVE, UPCOMING
from .schemas_checkout import BookAgainOut

NOTHING_TO_BOOK = ("", "none needed", "only if not better", "when results are back")


def repeats() -> select:
    """Prescriptions a doctor repeated without seeing the patient. They aren't visits."""
    return select(RepeatRequest.new_consultation_id).where(RepeatRequest.new_consultation_id.is_not(None))


def coming_visit(db: Session, patient_id: str, now: datetime | None = None) -> Appointment | None:
    return db.scalar(
        select(Appointment)
        .where(
            Appointment.patient_id == patient_id,
            Appointment.status.in_(UPCOMING),
            Appointment.starts_at > (now or datetime.now(timezone.utc)),
        )
        .order_by(Appointment.starts_at)
        .limit(1)
    )


def seen_since(db: Session, c: Consultation) -> bool:
    """The patient was here again, or missed a later visit, so this follow-up is out of date."""
    came = db.scalar(
        select(Appointment.id)
        .where(
            Appointment.patient_id == c.patient_id,
            Appointment.id != (c.appointment_id or ""),
            Appointment.starts_at > c.signed_at,
            Appointment.status.not_in((*UPCOMING, AppointmentStatus.cancelled)),
        )
        .limit(1)
    )
    later = db.scalar(
        select(Consultation.id)
        .where(
            Consultation.patient_id == c.patient_id,
            Consultation.id != c.id,
            Consultation.status == ConsultationStatus.signed,
            Consultation.signed_at > c.signed_at,
            Consultation.id.not_in(repeats()),
        )
        .limit(1)
    )
    return came is not None or later is not None


def _bookable_type(db: Session, practice_id: str, name: str) -> str | None:
    kind = visit_types.find(db, practice_id, name)
    if kind is not None:
        return name if kind.online else None
    any_set_up = db.scalar(select(VisitType.id).where(VisitType.practice_id == practice_id).limit(1))
    return None if any_set_up else name


def book_again(
    db: Session, practice_id: str, patient_id: str, doctor_id: str | None, kind: str, day: date | None
) -> BookAgainOut:
    doctor = db.get(StaffUser, doctor_id) if doctor_id else None
    return BookAgainOut(
        patient_id=patient_id,
        practitioner_id=doctor.id if doctor is not None and doctor.is_active else None,
        visit_type=_bookable_type(db, practice_id, kind),
        day=day,
    )


def follow_up_booking(db: Session, c: Consultation) -> BookAgainOut:
    return book_again(db, c.practice_id, c.patient_id, c.practitioner_id, "Follow-up", c.follow_up_due)


def booked_again(db: Session, missed: Appointment) -> bool:
    """A visit made after the one they missed, or in its place."""
    return (
        db.scalar(
            select(Appointment.id)
            .where(
                Appointment.patient_id == missed.patient_id,
                Appointment.id != missed.id,
                Appointment.status.not_in(INACTIVE),
                or_(
                    Appointment.rescheduled_from_id == missed.id,
                    Appointment.created_at > missed.starts_at,
                ),
            )
            .limit(1)
        )
        is not None
    )
