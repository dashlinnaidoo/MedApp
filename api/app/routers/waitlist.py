"""The waiting list, for patients (/portal/waitlist) and reception (/waitlist)."""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, waitlist
from ..db import get_db
from ..models import BookingSource, Patient, Role, StaffUser, WaitlistEntry, WaitlistOffer
from ..realtime import hub
from ..scheduling import local_day
from ..schemas import AppointmentOut
from ..schemas_before_visit import OfferOut, PortalWaitlistIn, StaffWaitlistIn, WaitlistOut, WaitlistUpdate
from ..security import FRONT_DESK, require_roles
from .patients import get_patient
from .portal import _allowed_patient_ids, current_patient

router = APIRouter(tags=["waiting list"])
DB = Annotated[Session, Depends(get_db)]
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
Me = Annotated[Patient, Depends(current_patient)]


def _check(db: Session, practice_id: str, practitioner_id: str | None, first: date, last: date) -> None:
    doctor = db.get(StaffUser, practitioner_id) if practitioner_id else None
    if practitioner_id and (
        doctor is None
        or doctor.practice_id != practice_id
        or doctor.role != Role.doctor
        or not doctor.is_active
    ):
        raise HTTPException(404, "Doctor not found")
    if last < first:
        raise HTTPException(422, "The last day can't be before the first day")
    if last < local_day(datetime.now(timezone.utc)):
        raise HTTPException(422, "Those days are already past")
    if last > first + timedelta(days=90):
        raise HTTPException(422, "Please choose at most three months")


def _out(db: Session, entries: list[WaitlistEntry]) -> list[WaitlistOut]:
    now = datetime.now(timezone.utc)
    out = []
    for e in entries:
        p = db.get(Patient, e.patient_id)
        doctor = db.get(StaffUser, e.practitioner_id) if e.practitioner_id else None
        row = WaitlistOut.model_validate(e)
        row.patient_name = f"{p.first_name} {p.last_name}"
        row.patient_mobile = p.mobile_number or p.proxy_mobile
        row.practitioner_name = doctor.full_name if doctor else ""
        offer = waitlist.open_offer(db, e) if e.status == "offered" else None
        if offer is not None and offer.expires_at > now and waitlist.still_open(db, offer):
            row.offer = OfferOut.model_validate(offer)
            row.offer.practitioner_name = db.get(StaffUser, offer.practitioner_id).full_name
        out.append(row)
    return out


def _active(db: Session, *where) -> list[WaitlistOut]:
    rows = db.scalars(
        select(WaitlistEntry)
        .where(WaitlistEntry.status.in_(waitlist.ACTIVE), *where)
        .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
    )
    return _out(db, list(rows))


def _take(db: Session, offer: WaitlistOffer, actor: str, source: BookingSource):
    appt = waitlist.accept(db, offer, actor, source)
    db.commit()
    hub.notify(offer.practice_id, {"type": "appointment.created", "id": appt.id})
    return appt


# --- patients ------------------------------------------------------------------


def _my_entry(db: Session, patient: Patient, entry_id: str) -> WaitlistEntry:
    e = db.get(WaitlistEntry, entry_id)
    if e is None or e.patient_id not in _allowed_patient_ids(db, patient):
        raise HTTPException(404, "You are not on the waiting list for this")
    return e


def _my_offer(db: Session, patient: Patient, offer_id: str) -> WaitlistOffer:
    o = db.get(WaitlistOffer, offer_id)
    if o is None:
        raise HTTPException(404, "Offer not found")
    _my_entry(db, patient, o.entry_id)
    return o


@router.get("/portal/waitlist", response_model=list[WaitlistOut])
def my_waitlist(patient: Me, db: DB):
    return _active(db, WaitlistEntry.patient_id.in_(_allowed_patient_ids(db, patient)))


@router.post("/portal/waitlist", response_model=WaitlistOut, status_code=201)
def join(body: PortalWaitlistIn, patient: Me, db: DB):
    target_id = body.for_patient_id or patient.id
    if target_id not in _allowed_patient_ids(db, patient):
        raise HTTPException(403, "You can only do this for yourself or your dependants")
    _check(db, patient.practice_id, body.practitioner_id, body.from_day, body.to_day)
    entry = waitlist.join(
        db, db.get(Patient, target_id), f"patient:{patient.id}", **body.model_dump(exclude={"for_patient_id"})
    )
    db.commit()
    return _out(db, [entry])[0]


@router.post("/portal/waitlist/{entry_id}/cancel", status_code=204)
def leave(entry_id: str, patient: Me, db: DB):
    waitlist.leave(db, _my_entry(db, patient, entry_id), f"patient:{patient.id}")
    db.commit()


@router.post("/portal/waitlist/offers/{offer_id}/accept", response_model=AppointmentOut)
def accept(offer_id: str, patient: Me, db: DB, source: BookingSource = BookingSource.patient_app):
    if source not in (BookingSource.patient_app, BookingSource.patient_web):
        raise HTTPException(422, "Invalid source")
    return _take(db, _my_offer(db, patient, offer_id), f"patient:{patient.id}", source)


@router.post("/portal/waitlist/offers/{offer_id}/decline", status_code=200)
def decline(offer_id: str, patient: Me, db: DB) -> dict:
    waitlist.decline(db, _my_offer(db, patient, offer_id), f"patient:{patient.id}")
    db.commit()
    return {"ok": True}


# --- reception -----------------------------------------------------------------


def _entry(db: Session, user: StaffUser, entry_id: str) -> WaitlistEntry:
    e = db.get(WaitlistEntry, entry_id)
    if e is None or e.practice_id != user.practice_id:
        raise HTTPException(404, "This patient isn't on the waiting list any more")
    return e


def _offer(db: Session, user: StaffUser, offer_id: str) -> WaitlistOffer:
    o = db.get(WaitlistOffer, offer_id)
    if o is None or o.practice_id != user.practice_id:
        raise HTTPException(404, "Offer not found")
    return o


@router.get("/waitlist", response_model=list[WaitlistOut])
def everyone(user: Staff, db: DB):
    return _active(db, WaitlistEntry.practice_id == user.practice_id)


@router.post("/waitlist", response_model=WaitlistOut, status_code=201)
def add(body: StaffWaitlistIn, user: Staff, db: DB):
    patient = get_patient(db, user.practice_id, body.patient_id)
    _check(db, user.practice_id, body.practitioner_id, body.from_day, body.to_day)
    entry = waitlist.join(db, patient, user.id, **body.model_dump(exclude={"patient_id"}))
    db.commit()
    return _out(db, [entry])[0]


@router.patch("/waitlist/{entry_id}", response_model=WaitlistOut)
def change(entry_id: str, body: WaitlistUpdate, user: Staff, db: DB):
    entry = _entry(db, user, entry_id)
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        if v is not None or k == "practitioner_id":
            setattr(entry, k, v)
    _check(db, user.practice_id, entry.practitioner_id, entry.from_day, entry.to_day)
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="update",
        entity="waitlist_entry",
        entity_id=entry.id,
        detail={"fields": sorted(changes)},
    )
    db.commit()
    hub.notify(user.practice_id, {"type": "waitlist.changed"})
    return _out(db, [entry])[0]


@router.post("/waitlist/{entry_id}/cancel", status_code=204)
def remove(entry_id: str, user: Staff, db: DB):
    waitlist.leave(db, _entry(db, user, entry_id), user.id)
    db.commit()


@router.post("/waitlist/offers/{offer_id}/accept", response_model=AppointmentOut)
def accept_for(offer_id: str, user: Staff, db: DB):
    """The patient phoned to say yes."""
    return _take(db, _offer(db, user, offer_id), user.id, BookingSource.phone_call)


@router.post("/waitlist/offers/{offer_id}/decline", status_code=200)
def decline_for(offer_id: str, user: Staff, db: DB) -> dict:
    waitlist.decline(db, _offer(db, user, offer_id), user.id)
    db.commit()
    return {"ok": True}
