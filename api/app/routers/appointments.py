from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import Appointment, AppointmentStatus, BookingSource, Patient, StaffUser
from ..notifications import send_to_patient
from ..realtime import hub
from ..schemas import AppointmentIn, AppointmentOut, QueueEntry, StatusIn
from ..security import FRONT_DESK, require_roles
from ..services import day_bounds, estimate_wait, local_when, new_reference, waiting_queue
from .patients import get_patient

router = APIRouter(prefix="/appointments", tags=["appointments"])
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
DB = Annotated[Session, Depends(get_db)]


def booking_message(appt: Appointment) -> str:
    when = local_when(appt.starts_at)
    return (
        f"Your appointment is booked for {when}. Ref {appt.reference}. "
        "Show this code or your ID at reception to check in."
    )


def create_appointment(db: Session, practice_id: str, patient: Patient, **fields) -> Appointment:
    appt = Appointment(practice_id=practice_id, patient_id=patient.id,
                       reference=new_reference(), **fields)
    if appt.source == BookingSource.walk_in:
        appt.status = AppointmentStatus.checked_in
        appt.checked_in_at = datetime.now(timezone.utc)
    db.add(appt)
    db.flush()
    if appt.source != BookingSource.walk_in:
        send_to_patient(db, patient, booking_message(appt))
    return appt


@router.post("", response_model=AppointmentOut, status_code=201)
def book(body: AppointmentIn, user: Staff, db: DB):
    """Reception booking. Reception may double-book (e.g. emergencies), unlike
    patients, who can only pick open slots."""
    patient = get_patient(db, user.practice_id, body.patient_id)
    if body.practitioner_id:
        doc = db.get(StaffUser, body.practitioner_id)
        if doc is None or doc.practice_id != user.practice_id:
            raise HTTPException(404, "Practitioner not found")
    appt = create_appointment(db, user.practice_id, patient, **body.model_dump(exclude={"patient_id"}))
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="create",
                 entity="appointment", entity_id=appt.id)
    db.commit()
    hub.notify(user.practice_id, {"type": "appointment.created", "id": appt.id})
    return appt


@router.get("", response_model=list[AppointmentOut])
def list_for_day(user: Staff, db: DB, day: Annotated[datetime | None, Query()] = None):
    start, end = day_bounds(day or datetime.now(timezone.utc))
    stmt = (
        select(Appointment)
        .where(Appointment.practice_id == user.practice_id,
               Appointment.starts_at >= start, Appointment.starts_at <= end)
        .order_by(Appointment.starts_at)
    )
    return list(db.scalars(stmt))


@router.get("/queue", response_model=list[QueueEntry])
def queue(user: Staff, db: DB):
    q = waiting_queue(db, user.practice_id)
    return [
        QueueEntry(
            appointment=a,
            patient_name=f"{a.patient.first_name} {a.patient.last_name}",
            estimated_wait_minutes=estimate_wait(q, a),
        )
        for a in q
    ]


@router.patch("/{appointment_id}/status", response_model=AppointmentOut)
def set_status(appointment_id: str, body: StatusIn, user: Staff, db: DB):
    appt = db.get(Appointment, appointment_id)
    if appt is None or appt.practice_id != user.practice_id:
        raise HTTPException(404, "Appointment not found")
    old = appt.status
    appt.status = body.status
    if body.status == AppointmentStatus.checked_in and appt.checked_in_at is None:
        appt.checked_in_at = datetime.now(timezone.utc)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="status",
                 entity="appointment", entity_id=appt.id,
                 detail={"from": old.value, "to": body.status.value,
                         **({"reason": body.reason} if body.reason else {})})
    db.commit()
    hub.notify(user.practice_id, {"type": "queue.changed", "id": appt.id,
                                  "status": appt.status.value})
    return appt


@router.get("/by-patient/{patient_id}", response_model=list[AppointmentOut])
def for_patient(patient_id: str, user: Staff, db: DB):
    get_patient(db, user.practice_id, patient_id)
    return list(db.scalars(select(Appointment).where(Appointment.patient_id == patient_id)
                           .order_by(Appointment.starts_at.desc())))
