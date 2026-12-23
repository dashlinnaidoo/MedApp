"""Checking in with the QR code on the poster at reception."""

import hmac
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, qr, visit_flow
from ..db import get_db
from ..models import Appointment, AppointmentStatus, Practice, StaffUser
from ..poster import poster_url, practice_code
from ..realtime import hub
from ..scheduling import UPCOMING
from ..schemas_visit import ArriveIn, ArriveOut, ArriveVisitOut, PosterOut
from ..security import FRONT_DESK, require_roles
from ..services import WAITING, day_bounds, local_when
from .portal import Me, _allowed_patient_ids

router = APIRouter(tags=["check-in"])
DB = Annotated[Session, Depends(get_db)]
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
HERE = (*WAITING, AppointmentStatus.with_doctor)


@router.get("/checkin-poster", response_model=PosterOut)
def poster(user: Staff, db: DB):
    url = poster_url(user.practice_id)
    grid = qr.encode(url)
    return PosterOut(practice_name=db.get(Practice, user.practice_id).name, url=url,
                     size=len(grid) + 8, path=qr.svg_path(grid))


def _out(state: str, visits: list[Appointment]) -> ArriveOut:
    return ArriveOut(state=state, visits=[
        ArriveVisitOut(appointment_id=a.id, patient_name=a.patient_name, starts_at=a.starts_at,
                       consultation_type=a.consultation_type, practitioner_name=a.practitioner_name,
                       here=a.status in HERE) for a in visits])


def _nothing_today(db: Session, family: set[str], end: datetime) -> str:
    coming = db.scalar(select(Appointment).where(
        Appointment.patient_id.in_(family), Appointment.starts_at > end, Appointment.status.in_(UPCOMING),
    ).order_by(Appointment.starts_at).limit(1))
    then = f" Your next visit is on {local_when(coming.starts_at)}." if coming else ""
    return f"You have no visit booked for today.{then} Please speak to reception."


@router.post("/portal/arrive", response_model=ArriveOut)
def arrive(body: ArriveIn, patient: Me, db: DB):
    """The patient scanned the poster. With one visit today they are checked in; with more
    they choose, so a second scan never checks in this afternoon's visit by accident."""
    code = practice_code(patient.practice_id)
    if not hmac.compare_digest(body.code.strip().upper().encode(), code.encode()):
        raise HTTPException(404, "This check-in code isn't for this practice. Please check in at reception.")
    family = _allowed_patient_ids(db, patient)
    start, end = day_bounds(datetime.now(timezone.utc))
    today = list(db.scalars(select(Appointment).where(
        Appointment.practice_id == patient.practice_id, Appointment.patient_id.in_(family),
        Appointment.starts_at >= start, Appointment.starts_at <= end,
        Appointment.status.in_((*visit_flow.ARRIVING, *HERE))).order_by(Appointment.starts_at)))
    if body.appointment_id:
        today = [a for a in today if a.id == body.appointment_id]
    if not today:
        raise HTTPException(404, _nothing_today(db, family, end))
    if len(today) > 1:
        return _out("choose", today)
    appt = today[0]
    if not visit_flow.check_in(db, appt):
        return _out("already_here", [appt])
    audit.record(db, practice_id=appt.practice_id, actor=f"patient:{patient.id}", action="check_in",
                 entity="appointment", entity_id=appt.id, detail={"via": "poster"})
    db.commit()
    hub.notify(appt.practice_id, {"type": "queue.changed", "id": appt.id, "status": appt.status.value})
    return _out("checked_in", [appt])
