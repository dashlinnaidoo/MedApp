from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, prepare, visit_types, waitlist
from ..activity import visit_activity
from ..blockers import with_holding_up
from ..calendar import calendar_url
from ..db import get_db
from ..follow_up import follow_up_booked
from ..models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Consultation,
    Patient,
    Role,
    StaffUser,
)
from ..notifications import notify_patient
from ..realtime import hub
from ..scheduling import (
    away_reason,
    bookings_to_move,
    closed_reason,
    is_open,
    local_day,
    other_visit,
    slot_length,
)
from ..schemas import ActivityOut, AppointmentIn, AppointmentOut, CallIn, StatusIn
from ..schemas_visit import QueueRowOut, StaffAppointmentOut
from ..security import CLINICAL, FRONT_DESK, require_roles
from ..services import (
    WAITING,
    day_bounds,
    ensure_doctor_free,
    estimate_wait,
    local_when,
    new_reference,
    place_in_line,
    reserve_calendar,
    reserve_patient,
    waiting_queue,
)
from ..tasks import close_for_visit
from ..visit_flow import ARRIVING, check_in, stamp
from .patients import get_patient

router = APIRouter(prefix="/appointments", tags=["appointments"])
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
Clinician = Annotated[StaffUser, Depends(require_roles(*CLINICAL))]
DB = Annotated[Session, Depends(get_db)]


# Patients who weren't at the desk when they booked get a link to do their paperwork at home.
SEND_LINK = (BookingSource.patient_app, BookingSource.patient_web, BookingSource.phone_call)


def booking_message(appt: Appointment, prep_link: str = "") -> str:
    when = local_when(appt.starts_at)
    return (
        f"Your appointment is booked for {when}. Ref {appt.reference}. "
        "Show this code or your ID at reception to check in. "
        f"Add it to your calendar: {calendar_url(appt.id)}"
        + (f" Get ready before you come: {prep_link}" if prep_link else "")
    )


def create_appointment(db: Session, practice_id: str, patient: Patient, *,
                       replaces: Appointment | None = None, **fields) -> Appointment:
    walk_in = fields["source"] == BookingSource.walk_in
    reserve_patient(db, patient.id)
    if walk_in:
        here = db.scalar(select(Appointment).where(
            Appointment.patient_id == patient.id,
            Appointment.status.in_((*WAITING, AppointmentStatus.with_doctor))).limit(1))
        if here is not None:
            doctor = f" with {here.practitioner_name}" if here.practitioner_name else ""
            raise HTTPException(409, f"{here.patient_name} is already here for a visit{doctor}.")
    else:
        clash = other_visit(db, patient.id, fields["starts_at"], fields.get("duration_minutes", 15),
                            ignore_id=replaces.id if replaces else None)
        if clash is not None:
            doctor = f" with {clash.practitioner_name}" if clash.practitioner_name else ""
            raise HTTPException(409, f"{clash.patient_name} already has a visit{doctor} on "
                                     f"{local_when(clash.starts_at)}. Please pick another time.")
    appt = Appointment(practice_id=practice_id, patient_id=patient.id,
                       reference=new_reference(), **fields)
    if appt.source == BookingSource.walk_in:
        stamp(appt, AppointmentStatus.checked_in)
    db.add(appt)
    db.flush()
    follow_up_booked(db, appt)
    if appt.source != BookingSource.walk_in:
        kept = replaces is not None and prepare.carry_over(db, replaces, appt)
        send_link = appt.source in SEND_LINK and not kept and prepare.can_get_link(db, patient)
        link = prepare.new_link(db, appt) if send_link else ""
        notify_patient(db, patient, "Appointment booked", booking_message(appt, link),
                       {"type": "appointment", "appointment_id": appt.id})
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
    # Walk-ins can still be helped on a public holiday, but not by a doctor who is away.
    check = away_reason if body.source == BookingSource.walk_in else closed_reason
    closed = check(db, user.practice_id, body.practitioner_id, local_day(body.starts_at))
    if closed:
        raise HTTPException(409, f"{closed} Please choose another day or doctor.")
    fields = body.model_dump(exclude={"patient_id", "replaces_id", "only_if_open"})
    if "duration_minutes" not in body.model_fields_set:
        fields["duration_minutes"] = (
            visit_types.minutes_for(db, user.practice_id, body.consultation_type)
            or slot_length(db, user.practice_id, body.practitioner_id, body.starts_at))
    if body.practitioner_id and body.source != BookingSource.walk_in:
        reserve_calendar(db, body.practitioner_id)
        if body.only_if_open and not is_open(db, user.practice_id, body.practitioner_id, body.starts_at,
                                             fields["duration_minutes"], include_urgent=True,
                                             ignore_id=body.replaces_id):
            raise HTTPException(409, "That time has just been taken. Please pick another.")
    replaces = None
    if body.replaces_id:
        replaces = _appt(db, user.practice_id, body.replaces_id)
        if replaces.patient_id != patient.id or replaces.status not in MOVABLE:
            raise HTTPException(409, "That booking can no longer be moved. Please refresh the day sheet.")
    appt = create_appointment(db, user.practice_id, patient, replaces=replaces, **fields)
    if replaces is not None:
        audit.record(db, practice_id=user.practice_id, actor=user.id, action="status", entity="appointment",
                     entity_id=replaces.id, detail={"from": replaces.status.value, "to": "cancelled",
                                                    "reason": "Rescheduled", "moved_to": appt.id})
        replaces.status = AppointmentStatus.cancelled
        close_for_visit(db, replaces, "The booking was moved", user.id)
        if replaces.practitioner_id:
            waitlist.offer_slot(db, replaces.practitioner_id, replaces.starts_at, replaces.duration_minutes)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="create",
                 entity="appointment", entity_id=appt.id)
    db.commit()
    hub.notify(user.practice_id, {"type": "appointment.created", "id": appt.id})
    return appt


@router.get("", response_model=list[StaffAppointmentOut])
def list_for_day(user: Staff, db: DB, day: Annotated[datetime | None, Query()] = None):
    start, end = day_bounds(day or datetime.now(timezone.utc))
    stmt = (
        select(Appointment)
        .where(Appointment.practice_id == user.practice_id,
               Appointment.starts_at >= start, Appointment.starts_at <= end)
        .order_by(Appointment.starts_at)
    )
    return [with_holding_up(db, a) for a in db.scalars(stmt)]


@router.get("/to-move", response_model=list[AppointmentOut])
def to_move(user: Staff, db: DB):
    """Upcoming bookings at times that are now closed: a doctor's day off or changed
    hours, a practice closure or a public holiday. A doctor sees only their own."""
    return bookings_to_move(db, user.practice_id, user.id if user.role == Role.doctor else None)


@router.get("/queue", response_model=list[QueueRowOut])
def queue(user: Staff, db: DB):
    q = waiting_queue(db, user.practice_id)
    return [
        QueueRowOut(
            appointment=with_holding_up(db, a),
            patient_name=a.patient_name,
            estimated_wait_minutes=estimate_wait(db, q, a),
            place=place_in_line(db, q, a),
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
    if body.status == AppointmentStatus.checked_in and old in ARRIVING:
        check_in(db, appt)
    elif body.status != old:
        stamp(appt, body.status)
    if (body.status == AppointmentStatus.cancelled and old != body.status and body.reason != "Rescheduled"
            and appt.starts_at > datetime.now(timezone.utc)):
        # Moving a booking already sends the new time, so only a real cancellation does this.
        notify_patient(db, appt.patient, "Appointment cancelled",
                       f"Your appointment on {local_when(appt.starts_at)} has been "
                       "cancelled. Call the practice or use the app to book another time.",
                       {"type": "appointment", "appointment_id": appt.id})
    if body.status == AppointmentStatus.cancelled:
        close_for_visit(db, appt, "The booking was cancelled", user.id)
        if appt.practitioner_id and old in (AppointmentStatus.booked, AppointmentStatus.confirmed):
            waitlist.offer_slot(db, appt.practitioner_id, appt.starts_at, appt.duration_minutes)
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


@router.get("/{appointment_id}/activity", response_model=list[ActivityOut])
def activity(appointment_id: str, user: Staff, db: DB):
    """What happened with this visit and who did it, in plain words, without clinical details."""
    return visit_activity(db, _appt(db, user.practice_id, appointment_id), user)


MOVABLE = (AppointmentStatus.booked, AppointmentStatus.confirmed, AppointmentStatus.no_show)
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
    stamp(appt, AppointmentStatus.with_doctor if to == "doctor" else AppointmentStatus.with_nurse)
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
    stamp(appt, AppointmentStatus.ready_for_doctor)
    notify_patient(db, appt.patient, "Thank you",
                   "Please take a seat in the waiting room. The doctor will call you next.",
                   {"type": "ready_for_doctor", "appointment_id": appt.id})
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="vitals_done",
                 entity="appointment", entity_id=appt.id)
    db.commit()
    hub.notify(user.practice_id, {"type": "vitals.done", "id": appt.id,
                                  "patient_name": appt.patient_name})
    return appt
