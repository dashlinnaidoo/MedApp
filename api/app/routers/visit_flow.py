"""Moving patients through the practice: what to prepare, what holds them up, how long they wait."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import audit, visit_flow
from ..blockers import blockers
from ..db import get_db
from ..models import AppointmentStatus, Role, StaffUser
from ..realtime import hub
from ..schemas_visit import BlockerOut, NursePrepIn, StaffAppointmentOut, WaitingNowOut, WaitingReportOut
from ..security import FRONT_DESK, require_roles
from ..services import estimate_wait, place_in_line, waiting_queue
from ..waiting_report import waiting_report
from .appointments import _appt
from .portal import Me, _allowed_patient_ids

router = APIRouter(tags=["visit flow"])
DB = Annotated[Session, Depends(get_db)]
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
Manager = Annotated[StaffUser, Depends(require_roles(Role.practice_manager))]


@router.get("/reports/waiting", response_model=WaitingReportOut)
def waiting(user: Manager, db: DB, first: Annotated[date, Query(alias="from")],
            last: Annotated[date, Query(alias="to")]):
    if last < first:
        raise HTTPException(422, "The last day can't be before the first day.")
    if (last - first).days > 366:
        raise HTTPException(422, "Please choose a year or less.")
    return waiting_report(db, user.practice_id, first, last)


@router.get("/appointments/{appointment_id}", response_model=StaffAppointmentOut)
def one_visit(appointment_id: str, user: Staff, db: DB):
    return _appt(db, user.practice_id, appointment_id)


@router.put("/appointments/{appointment_id}/nurse-prep", response_model=StaffAppointmentOut)
def nurse_prep(appointment_id: str, body: NursePrepIn, user: Staff, db: DB):
    """What the nurse should have ready for this visit, e.g. a fasting glucose test."""
    appt = _appt(db, user.practice_id, appointment_id)
    text = body.text.strip() or None
    if text == appt.nurse_prep:
        return appt
    appt.nurse_prep = text
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="nurse_prep",
                 entity="appointment", entity_id=appt.id)
    if appt.status == AppointmentStatus.checked_in and user.role != Role.nurse:
        visit_flow.tell_nurses(db, appt)
    db.commit()
    hub.notify(user.practice_id, {"type": "queue.changed", "id": appt.id, "status": appt.status.value})
    return appt


@router.get("/appointments/{appointment_id}/blockers", response_model=list[BlockerOut])
def what_holds_them_up(appointment_id: str, user: Staff, db: DB):
    """Everything this patient is waiting for right now, what the desk can fix first."""
    return blockers(db, _appt(db, user.practice_id, appointment_id))


@router.get("/portal/waiting", response_model=list[WaitingNowOut])
def my_place(patient: Me, db: DB):
    """Where the family's visits are in the waiting room. Empty when nobody is waiting."""
    q = waiting_queue(db, patient.practice_id)
    family = _allowed_patient_ids(db, patient)
    return [WaitingNowOut(appointment_id=a.id, patient_name=a.patient_name, status=a.status.value,
                          place=place_in_line(db, q, a), minutes=estimate_wait(db, q, a))
            for a in q if a.patient_id in family]
