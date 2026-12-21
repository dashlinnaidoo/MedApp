from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..calendar import calendar_url
from ..db import get_db
from ..models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Consultation,
    Patient,
    Role,
    StaffUser,
)
from ..notifications import notify_patient, send_to_patient
from ..realtime import hub
from ..schemas import AppointmentIn, AppointmentOut, CallIn, QueueEntry, StatusIn
from ..security import CLINICAL, FRONT_DESK, require_roles
from ..services import (
    day_bounds,
    ensure_doctor_free,
    estimate_wait,
    local_when,
    new_reference,
    waiting_queue,
)
from .patients import get_patient

router = APIRouter(prefix="/appointments", tags=["appointments"])
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
Clinician = Annotated[StaffUser, Depends(require_roles(*CLINICAL))]
DB = Annotated[Session, Depends(get_db)]


def booking_message(appt: Appointment) -> str:
    when = local_when(appt.starts_at)
    return (
        f"Your appointment is booked for {when}. Ref {appt.reference}. "
        "Show this code or your ID at reception to check in. "
        f"Add it to your calendar: {calendar_url(appt.id)}"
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
    if old == AppointmentStatus.completed and body.status != old:
        raise HTTPException(409, "This visit is finished, so its status can't change")
    if old == AppointmentStatus.with_doctor and body.status == AppointmentStatus.checked_in:
        # Back to the waiting room: keep the place after the nurse if vitals are done.
        c = db.scalar(select(Consultation).where(Consultation.appointment_id == appt.id))
        if c is not None and c.vitals:
            body.status = AppointmentStatus.ready_for_doctor
    if body.status == AppointmentStatus.with_doctor and old != AppointmentStatus.with_doctor:
        ensure_doctor_free(db, appt.practitioner_id, appt)
    appt.status = body.status
    if body.status == AppointmentStatus.checked_in and appt.checked_in_at is None:
        appt.checked_in_at = datetime.now(timezone.utc)
    if (body.status == AppointmentStatus.cancelled and old != body.status and body.reason != "Rescheduled"
            and appt.starts_at > datetime.now(timezone.utc)):
        # Moving a booking already sends the new time, so only a real cancellation does this.
        send_to_patient(db, appt.patient, f"Your appointment on {local_when(appt.starts_at)} has been "
                                          "cancelled. Call the practice or use the app to book another time.")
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


def _appt(db: Session, practice_id: str, appointment_id: str) -> Appointment:
    appt = db.get(Appointment, appointment_id)
    if appt is None or appt.practice_id != practice_id:
        raise HTTPException(404, "Appointment not found")
    return appt


CALLABLE = {
    # A nurse calls patients who are waiting; a doctor calls them once the
    # nurse has finished (or straight from the waiting room, e.g. no vitals).
    "nurse": (AppointmentStatus.checked_in, AppointmentStatus.with_nurse),
    "doctor": (AppointmentStatus.checked_in, AppointmentStatus.with_nurse,
               AppointmentStatus.ready_for_doctor, AppointmentStatus.with_doctor),
}


@router.post("/{appointment_id}/call", response_model=AppointmentOut)
def call_patient(appointment_id: str, body: CallIn, user: Clinician, db: DB):
    """Call the patient from the waiting room. Their phone gets a notification
    (or an SMS) telling them where to go, and every screen updates."""
    appt = _appt(db, user.practice_id, appointment_id)
    to = "doctor" if user.role == Role.doctor else "nurse"
    if appt.status not in CALLABLE[to]:
        raise HTTPException(409, "This patient isn't waiting to be called")
    if to == "doctor":
        ensure_doctor_free(db, user.id, appt)
    room = (body.room or "").strip()[:50] or ("the consulting room" if to == "doctor" else "the nurse's room")
    appt.status = AppointmentStatus.with_doctor if to == "doctor" else AppointmentStatus.with_nurse
    appt.called_at = datetime.now(timezone.utc)
    appt.called_to, appt.called_by_name, appt.called_room = to, user.full_name, room
    if to == "doctor":
        # Whoever calls the patient in is the doctor seeing them.
        appt.practitioner_id = user.id
    who = user.full_name if to == "doctor" else f"{user.full_name} (nurse)"
    notify_patient(db, appt.patient, "It's your turn",
                   f"{who} is ready for you. Please go to {room}.",
                   {"type": "called", "appointment_id": appt.id})
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="call",
                 entity="appointment", entity_id=appt.id, detail={"to": to, "room": room})
    db.commit()
    hub.notify(user.practice_id, {"type": "queue.changed", "id": appt.id, "status": appt.status.value})
    return appt


@router.post("/{appointment_id}/vitals-done", response_model=AppointmentOut)
def vitals_done(appointment_id: str, user: Clinician, db: DB):
    """The nurse has taken the vitals: the patient now waits for the doctor,
    whose screens show them as ready, with the vitals in the consultation."""
    appt = _appt(db, user.practice_id, appointment_id)
    if appt.status not in (AppointmentStatus.checked_in, AppointmentStatus.with_nurse):
        raise HTTPException(409, "This patient isn't with the nurse")
    c = db.scalar(select(Consultation).where(Consultation.appointment_id == appt.id))
    if c is None or not c.vitals:
        raise HTTPException(422, "Save the vitals first")
    appt.status = AppointmentStatus.ready_for_doctor
    notify_patient(db, appt.patient, "Thank you",
                   "Please take a seat in the waiting room. The doctor will call you next.",
                   {"type": "ready_for_doctor", "appointment_id": appt.id})
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="vitals_done",
                 entity="appointment", entity_id=appt.id)
    db.commit()
    hub.notify(user.practice_id, {"type": "vitals.done", "id": appt.id,
                                  "patient_name": appt.patient_name})
    return appt
