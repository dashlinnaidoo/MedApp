"""How the practice can be booked: kinds of visit, and times doctors keep for urgent visits."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import audit, visit_types
from ..db import get_db
from ..models import Patient, Role, StaffUser, Tariff, UrgentSlot, VisitType
from ..realtime import hub
from ..scheduling import open_slots
from ..schemas_before_visit import (
    PortalVisitTypeOut,
    UrgentSlotIn,
    UrgentSlotOut,
    VisitTypeIn,
    VisitTypeOut,
    VisitTypeUpdate,
)
from ..security import FRONT_DESK, require_roles
from .portal import current_patient

router = APIRouter(tags=["booking setup"])
DB = Annotated[Session, Depends(get_db)]
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
Manager = Annotated[StaffUser, Depends(require_roles(Role.practice_manager))]
Me = Annotated[Patient, Depends(current_patient)]


# --- kinds of visit ------------------------------------------------------------


def _type(db: Session, user: StaffUser, type_id: str) -> VisitType:
    t = db.get(VisitType, type_id)
    if t is None or t.practice_id != user.practice_id:
        raise HTTPException(404, "Kind of visit not found")
    return t


def _check(
    db: Session, user: StaffUser, name: str | None, tariff_code: str | None, ignore_id: str = ""
) -> None:
    if name and db.scalar(
        select(VisitType.id).where(
            VisitType.practice_id == user.practice_id, VisitType.name == name, VisitType.id != ignore_id
        )
    ):
        raise HTTPException(409, f"There is already a kind of visit called {name}")
    if (
        tariff_code
        and db.scalar(
            select(Tariff.id).where(Tariff.practice_id == user.practice_id, Tariff.code == tariff_code)
        )
        is None
    ):
        raise HTTPException(422, f"Code {tariff_code} isn't on the price list")


def _saved(db: Session, user: StaffUser, action: str, type_id: str) -> None:
    audit.record(
        db, practice_id=user.practice_id, actor=user.id, action=action, entity="visit_type", entity_id=type_id
    )
    db.commit()
    hub.notify(user.practice_id, {"type": "calendar.changed"})


@router.get("/visit-types", response_model=list[VisitTypeOut])
def list_types(user: Staff, db: DB):
    return list(
        db.scalars(
            select(VisitType)
            .where(VisitType.practice_id == user.practice_id)
            .order_by(VisitType.order, VisitType.name)
        )
    )


@router.post("/visit-types", response_model=VisitTypeOut, status_code=201)
def add_type(body: VisitTypeIn, user: Manager, db: DB):
    _check(db, user, body.name, body.tariff_code)
    t = VisitType(
        practice_id=user.practice_id, **{**body.model_dump(), "tariff_code": body.tariff_code or None}
    )
    db.add(t)
    db.flush()
    _saved(db, user, "create", t.id)
    return t


@router.patch("/visit-types/{type_id}", response_model=VisitTypeOut)
def change_type(type_id: str, body: VisitTypeUpdate, user: Manager, db: DB):
    t = _type(db, user, type_id)
    changes = body.model_dump(exclude_unset=True)
    _check(db, user, changes.get("name"), changes.get("tariff_code"), t.id)
    for k, v in changes.items():
        if k == "tariff_code":
            t.tariff_code = v or None
        elif v is not None:
            setattr(t, k, v)
    _saved(db, user, "update", t.id)
    return t


@router.delete("/visit-types/{type_id}", status_code=204)
def remove_type(type_id: str, user: Manager, db: DB):
    t = _type(db, user, type_id)
    db.delete(t)
    _saved(db, user, "delete", type_id)


@router.get("/portal/visit-types", response_model=list[PortalVisitTypeOut])
def my_visit_types(patient: Me, db: DB):
    """What patients can book themselves. Empty means the practice hasn't set any up."""
    out = []
    for t in visit_types.active_types(db, patient.practice_id, online_only=True):
        price = visit_types.tariff_for(db, patient.practice_id, t.name)
        out.append(
            PortalVisitTypeOut(
                name=t.name,
                minutes=t.minutes,
                price_cents=price.amount_cents if price and price.show_to_patients else None,
            )
        )
    return out


# --- urgent times --------------------------------------------------------------


def _doctor(db: Session, user: StaffUser, staff_id: str) -> StaffUser:
    u = db.get(StaffUser, staff_id)
    if u is None or u.practice_id != user.practice_id:
        raise HTTPException(404, "Staff member not found")
    return u


@router.get("/staff/{staff_id}/urgent-slots", response_model=list[UrgentSlotOut])
def urgent_slots(staff_id: str, user: Staff, db: DB):
    _doctor(db, user, staff_id)
    return list(
        db.scalars(
            select(UrgentSlot)
            .where(UrgentSlot.practitioner_id == staff_id)
            .order_by(UrgentSlot.weekday, UrgentSlot.start_time)
        )
    )


@router.put("/staff/{staff_id}/urgent-slots", response_model=list[UrgentSlotOut])
def set_urgent_slots(staff_id: str, body: list[UrgentSlotIn], user: Staff, db: DB):
    """Times each week that only staff can book. Bookings already made there stay."""
    u = _doctor(db, user, staff_id)
    if user.id != u.id and user.role not in (Role.receptionist, Role.practice_manager, Role.system_admin):
        raise HTTPException(403, "Only this doctor, reception or the practice manager can change these times")
    if u.role != Role.doctor:
        raise HTTPException(422, "Only doctors have times for urgent visits")

    def start(s: UrgentSlotIn) -> int:
        return s.start_time.hour * 60 + s.start_time.minute

    ordered = sorted(body, key=lambda s: (s.weekday, start(s)))
    for a, b in zip(ordered, ordered[1:], strict=False):
        if a.weekday == b.weekday and start(b) < start(a) + a.minutes:
            raise HTTPException(422, "Two urgent times on the same day overlap. Please check the times.")
    db.execute(delete(UrgentSlot).where(UrgentSlot.practitioner_id == u.id))
    for s in ordered:
        db.add(UrgentSlot(practice_id=user.practice_id, practitioner_id=u.id, **s.model_dump()))
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="update",
        entity="urgent_slots",
        entity_id=u.id,
    )
    db.commit()
    hub.notify(user.practice_id, {"type": "calendar.changed"})
    return ordered


@router.get("/availability/urgent")
def urgent_times(
    practitioner_id: str, day: date, user: Staff, db: DB, visit_type: str | None = None
) -> list[str]:
    """Open times that patients can't book, because the doctor keeps them for urgent visits."""
    _doctor(db, user, practitioner_id)
    args = (
        db,
        user.practice_id,
        practitioner_id,
        day,
        visit_types.minutes_for(db, user.practice_id, visit_type),
    )
    ordinary = set(open_slots(*args))
    return [s.isoformat() for s in open_slots(*args, include_urgent=True) if s not in ordinary]
