from datetime import date
from typing import Annotated

import pyotp
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import Practice, PractitionerSchedule, Role, StaffUser
from ..scheduling import open_slots
from ..schemas import (
    MfaSetupOut,
    PracticeIn,
    PractitionerOut,
    ScheduleBlock,
    StaffIn,
    StaffListOut,
    StaffUpdate,
)
from ..security import FRONT_DESK, current_user, hash_password, require_roles

router = APIRouter(tags=["staff & calendars"])
DB = Annotated[Session, Depends(get_db)]
Manager = Annotated[StaffUser, Depends(require_roles(Role.practice_manager))]
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
Anyone = Annotated[StaffUser, Depends(current_user)]
CLINICIANS = (Role.doctor, Role.nurse)


def _out(u: StaffUser) -> StaffListOut:
    return StaffListOut(id=u.id, practice_id=u.practice_id, email=u.email, full_name=u.full_name,
                        role=u.role, is_active=u.is_active, mfa_enabled=bool(u.mfa_secret),
                        hpcsa_number=u.hpcsa_number, qualification=u.qualification)


def _get(db: Session, practice_id: str, staff_id: str) -> StaffUser:
    u = db.get(StaffUser, staff_id)
    if u is None or u.practice_id != practice_id:
        raise HTTPException(404, "Staff member not found")
    return u


@router.get("/staff", response_model=list[StaffListOut])
def list_staff(user: Manager, db: DB):
    rows = db.scalars(select(StaffUser).where(StaffUser.practice_id == user.practice_id)
                      .order_by(StaffUser.full_name))
    return [_out(u) for u in rows]


@router.post("/staff", response_model=StaffListOut, status_code=201)
def add_staff(body: StaffIn, user: Manager, db: DB):
    email = body.email.lower()
    if db.scalar(select(StaffUser).where(StaffUser.email == email)):
        raise HTTPException(409, "That email is already in use")
    if body.role == Role.system_admin and user.role != Role.system_admin:
        raise HTTPException(403, "Only a system administrator can add administrators")
    u = StaffUser(practice_id=user.practice_id, email=email, full_name=body.full_name,
                  role=body.role, password_hash=hash_password(body.password),
                  hpcsa_number=body.hpcsa_number, qualification=body.qualification)
    db.add(u)
    db.flush()
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="create",
                 entity="staff", entity_id=u.id, detail={"role": body.role.value})
    db.commit()
    return _out(u)


@router.patch("/staff/{staff_id}", response_model=StaffListOut)
def update_staff(staff_id: str, body: StaffUpdate, user: Manager, db: DB):
    u = _get(db, user.practice_id, staff_id)
    if u.id == user.id and body.is_active is False:
        raise HTTPException(409, "You can't deactivate your own account")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(u, k, v)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="update",
                 entity="staff", entity_id=u.id, detail=body.model_dump(exclude_unset=True, mode="json"))
    db.commit()
    return _out(u)


@router.post("/auth/mfa/setup", response_model=MfaSetupOut, tags=["staff auth"])
def setup_mfa(user: Anyone, db: DB):
    """Turn on authenticator-app MFA for the signed-in staff member. Scan the
    returned URI as a QR code in Google Authenticator / Microsoft Authenticator."""
    secret = pyotp.random_base32()
    user.mfa_secret = secret
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="MediFlow Practice")
    return MfaSetupOut(secret=secret, otpauth_uri=uri)


PRACTICE_FIELDS = ("name", "bhf_practice_number", "address", "phone", "email", "vat_number")


def _practice_out(p: Practice) -> dict:
    return {"id": p.id, **{k: getattr(p, k) for k in PRACTICE_FIELDS}}


@router.get("/practice")
def my_practice(user: Anyone, db: DB):
    return _practice_out(db.get(Practice, user.practice_id))


@router.put("/practice")
def update_practice(body: PracticeIn, user: Manager, db: DB):
    """The details printed on prescriptions, medical certificates and invoices."""
    p = db.get(Practice, user.practice_id)
    for k, v in body.model_dump().items():
        v = v.strip() if isinstance(v, str) else v
        setattr(p, k, v or (p.name if k == "name" else None))
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="update",
                 entity="practice", entity_id=p.id)
    db.commit()
    return _practice_out(p)


@router.get("/practitioners", response_model=list[PractitionerOut])
def practitioners(user: Anyone, db: DB):
    rows = db.scalars(select(StaffUser).where(
        StaffUser.practice_id == user.practice_id, StaffUser.role == Role.doctor,
        StaffUser.is_active.is_(True)))
    return [PractitionerOut(id=u.id, full_name=u.full_name) for u in rows]


@router.get("/staff/{staff_id}/schedule", response_model=list[ScheduleBlock])
def get_schedule(staff_id: str, user: Staff, db: DB):
    _get(db, user.practice_id, staff_id)
    return db.scalars(select(PractitionerSchedule).where(
        PractitionerSchedule.practitioner_id == staff_id).order_by(
        PractitionerSchedule.weekday, PractitionerSchedule.start_time)).all()


@router.put("/staff/{staff_id}/schedule", response_model=list[ScheduleBlock])
def set_schedule(staff_id: str, blocks: list[ScheduleBlock], user: Manager, db: DB):
    u = _get(db, user.practice_id, staff_id)
    if u.role not in CLINICIANS:
        raise HTTPException(422, "Only doctors and nurses have appointment calendars")
    for b in blocks:
        if b.end_time <= b.start_time:
            raise HTTPException(422, "End time must be after start time")
    for old in db.scalars(select(PractitionerSchedule).where(
            PractitionerSchedule.practitioner_id == staff_id)):
        db.delete(old)
    for b in blocks:
        db.add(PractitionerSchedule(practice_id=user.practice_id, practitioner_id=staff_id,
                                    **b.model_dump()))
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="update",
                 entity="schedule", entity_id=staff_id)
    db.commit()
    return blocks


@router.get("/availability")
def availability(practitioner_id: str, day: date, user: Staff, db: DB) -> list[str]:
    _get(db, user.practice_id, practitioner_id)
    return [s.isoformat() for s in open_slots(db, user.practice_id, practitioner_id, day)]
