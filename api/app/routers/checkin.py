"""Check-in without a smartphone.

Used by the waiting-room kiosk (a practice-owned tablet) and by reception.
A patient can check in with the 6-character reference from their SMS or
printed appointment card, or with their ID number and date of birth.

Wrong tries are limited for each device's internet address (see ``limits``).
"""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, limits
from ..db import get_db
from ..models import Appointment, AppointmentStatus, Patient
from ..realtime import hub
from ..schemas import CheckInIn, CheckInOut, clean_id
from ..services import day_bounds, estimate_wait, waiting_queue

router = APIRouter(prefix="/checkin", tags=["check-in"])

NOT_FOUND = "We couldn't find a booking for today. Please see reception."
# Someone marked "didn't arrive" who turns up late can still check in.
BOOKABLE = (AppointmentStatus.booked, AppointmentStatus.confirmed, AppointmentStatus.no_show)


@router.post("", response_model=CheckInOut)
def check_in(body: CheckInIn, request: Request, db: Annotated[Session, Depends(get_db)]):
    if not body.reference and not (body.id_number and body.date_of_birth):
        raise HTTPException(422, "Give a booking reference, or ID number and date of birth")
    tries = limits.check_in(db, request)
    start, end = day_bounds(datetime.now(timezone.utc))
    stmt = select(Appointment).join(Patient).where(
        Appointment.practice_id == body.practice_id,
        Appointment.starts_at >= start,
        Appointment.starts_at <= end,
        Appointment.status.in_(BOOKABLE),
    )
    if body.reference:
        stmt = stmt.where(Appointment.reference == body.reference.strip().upper())
    else:
        stmt = stmt.where(
            Patient.id_number == clean_id(body.id_number),
            Patient.date_of_birth == body.date_of_birth,
        )

    appt = db.scalars(stmt.order_by(Appointment.starts_at)).first()
    if appt is None:
        raise HTTPException(404, NOT_FOUND)
    tries.give_back(db)

    appt.status = AppointmentStatus.checked_in
    appt.checked_in_at = datetime.now(timezone.utc)
    audit.record(db, practice_id=appt.practice_id, actor="kiosk", action="check_in",
                 entity="appointment", entity_id=appt.id)
    db.commit()
    hub.notify(appt.practice_id, {"type": "queue.changed", "id": appt.id,
                                  "status": appt.status.value})

    q = waiting_queue(db, appt.practice_id)
    position = next(i for i, a in enumerate(q, start=1) if a.id == appt.id)
    # Only the first name is shown on the kiosk screen, for privacy.
    return CheckInOut(
        first_name=appt.patient.first_name,
        appointment_time=appt.starts_at,
        queue_position=position,
        estimated_wait_minutes=estimate_wait(q, appt),
    )
