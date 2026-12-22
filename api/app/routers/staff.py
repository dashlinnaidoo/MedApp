from datetime import date, datetime, timedelta, timezone
from typing import Annotated

import pyotp
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, visit_types
from ..db import get_db
from ..holidays import public_holidays
from ..models import DayOff, Practice, PractitionerSchedule, Role, StaffDevice, StaffUser
from ..realtime import hub
from ..scheduling import bookings_to_move, days_off, local_day, open_slots, why_no_times
from ..schemas import (
    ClosedOut,
    DayOffIn,
    DayOffOut,
    DeviceIn,
    HolidayOut,
    HolidayWorkIn,
    MfaSetupOut,
    PracticeIn,
    PractitionerOut,
    ScheduleBlock,
    StaffIn,
    StaffListOut,
    StaffUpdate,
    WorkCalendarOut,
)
from ..security import FRONT_DESK, current_user, hash_password, require_roles
from ..services import reserve_calendar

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


@router.post("/staff-devices", status_code=204)
def register_staff_device(body: DeviceIn, user: Anyone, db: DB):
    """Remember this phone, so urgent and overdue tasks arrive as notifications."""
    dev = db.scalar(select(StaffDevice).where(StaffDevice.push_token == body.push_token))
    if dev is None:
        db.add(StaffDevice(practice_id=user.practice_id, staff_id=user.id, push_token=body.push_token,
                           platform=body.platform))
    else:
        dev.practice_id, dev.staff_id, dev.platform = user.practice_id, user.id, body.platform
    db.commit()


@router.post("/staff-devices/remove", status_code=204)
def remove_staff_device(body: DeviceIn, user: Anyone, db: DB):
    """Called on sign-out, so a shared phone stops getting this person's notifications."""
    dev = db.scalar(select(StaffDevice).where(StaffDevice.push_token == body.push_token,
                                              StaffDevice.staff_id == user.id))
    if dev:
        db.delete(dev)
        db.commit()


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


def _own_calendar(db: Session, user: StaffUser, staff_id: str) -> StaffUser:
    """Doctors and nurses control their own calendar; the practice manager controls all."""
    u = _get(db, user.practice_id, staff_id)
    if user.id != u.id and user.role not in (Role.practice_manager, Role.system_admin):
        raise HTTPException(403, "You can only change your own calendar")
    if u.role not in CLINICIANS:
        raise HTTPException(422, "Only doctors and nurses have appointment calendars")
    return u


def _today() -> date:
    return local_day(datetime.now(timezone.utc))


@router.get("/staff/{staff_id}/calendar", response_model=WorkCalendarOut)
def work_calendar(staff_id: str, user: Staff, db: DB):
    """Working days, days off, the coming year's public holidays, and the
    patients who are still booked on a closed day."""
    u = _get(db, user.practice_id, staff_id)
    today = _today()
    holidays = {**public_holidays(today.year), **public_holidays(today.year + 1)}
    return WorkCalendarOut(
        schedule=[ScheduleBlock.model_validate(b, from_attributes=True)
                  for b in get_schedule(staff_id, user, db)],
        works_public_holidays=bool(u.works_public_holidays),
        days_off=days_off(db, user.practice_id, u.id, today),
        holidays=[HolidayOut(day=d, name=n) for d, n in holidays.items()
                  if today <= d < today + timedelta(days=365)],
        to_move=bookings_to_move(db, user.practice_id, u.id))


@router.put("/staff/{staff_id}/public-holidays", response_model=HolidayWorkIn)
def set_holiday_work(staff_id: str, body: HolidayWorkIn, user: Staff, db: DB):
    u = _own_calendar(db, user, staff_id)
    u.works_public_holidays = body.works_public_holidays
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="update", entity="schedule",
                 entity_id=u.id, detail=body.model_dump())
    db.commit()
    hub.notify(user.practice_id, {"type": "calendar.changed"})
    return body


@router.get("/days-off", response_model=list[DayOffOut])
def practice_days_off(user: Staff, db: DB):
    """Upcoming days the whole practice is closed."""
    return days_off(db, user.practice_id, None, _today())


@router.post("/days-off", response_model=DayOffOut, status_code=201)
def add_day_off(body: DayOffIn, user: Staff, db: DB):
    if body.practitioner_id:
        _own_calendar(db, user, body.practitioner_id)
    elif user.role not in (Role.practice_manager, Role.system_admin):
        raise HTTPException(403, "Only the practice manager can close the whole practice")
    if body.last_day < body.first_day:
        raise HTTPException(422, "The last day off can't be before the first day")
    if body.last_day < _today():
        raise HTTPException(422, "Those days are already past")
    if (body.last_day - body.first_day).days > 366:
        raise HTTPException(422, "Days off can cover at most a year at a time. Please check the dates.")
    same = db.scalar(select(DayOff).where(
        DayOff.practice_id == user.practice_id, DayOff.practitioner_id == body.practitioner_id,
        DayOff.first_day <= body.first_day, DayOff.last_day >= body.last_day).limit(1))
    if same is not None:
        raise HTTPException(409, "Those days are already marked as off")
    # Wait for a booking being made right now, so it shows under "Bookings to move".
    if body.practitioner_id:
        reserve_calendar(db, body.practitioner_id)
    off = DayOff(practice_id=user.practice_id, practitioner_id=body.practitioner_id,
                 first_day=body.first_day, last_day=body.last_day, reason=(body.reason or "").strip() or None)
    db.add(off)
    db.flush()
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="create", entity="day_off",
                 entity_id=off.id, detail=body.model_dump(mode="json"))
    db.commit()
    hub.notify(user.practice_id, {"type": "calendar.changed"})
    return off


@router.delete("/days-off/{day_off_id}", status_code=204)
def remove_day_off(day_off_id: str, user: Staff, db: DB):
    off = db.get(DayOff, day_off_id)
    if off is None or off.practice_id != user.practice_id:
        raise HTTPException(404, "Day off not found")
    if off.practitioner_id:
        _own_calendar(db, user, off.practitioner_id)
    elif user.role not in (Role.practice_manager, Role.system_admin):
        raise HTTPException(403, "Only the practice manager can open the practice again")
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="delete", entity="day_off",
                 entity_id=off.id, detail={"first_day": off.first_day.isoformat(),
                                           "last_day": off.last_day.isoformat()})
    db.delete(off)
    db.commit()
    hub.notify(user.practice_id, {"type": "calendar.changed"})


@router.put("/staff/{staff_id}/schedule", response_model=list[ScheduleBlock])
def set_schedule(staff_id: str, blocks: list[ScheduleBlock], user: Staff, db: DB):
    """Weekly working days and hours. Doctors set their own; the manager can set anyone's."""
    _own_calendar(db, user, staff_id)
    for b in blocks:
        if b.end_time <= b.start_time:
            raise HTTPException(422, "End time must be after start time")
    ordered = sorted(blocks, key=lambda b: (b.weekday, b.start_time))
    for a, b in zip(ordered, ordered[1:], strict=False):
        if a.weekday == b.weekday and b.start_time < a.end_time:
            raise HTTPException(422, "Two sets of hours on the same day overlap. Please check the times.")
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
def availability(practitioner_id: str, day: date, user: Staff, db: DB,
                 visit_type: str | None = None) -> list[str]:
    _get(db, user.practice_id, practitioner_id)
    return [s.isoformat() for s in open_slots(db, user.practice_id, practitioner_id, day,
                                              visit_types.minutes_for(db, user.practice_id, visit_type))]


@router.get("/availability/closed", response_model=ClosedOut)
def availability_closed(practitioner_id: str, day: date, user: Staff, db: DB):
    """Why a day has no times, e.g. a public holiday or the doctor is away."""
    _get(db, user.practice_id, practitioner_id)
    return ClosedOut(reason=why_no_times(db, user.practice_id, practitioner_id, day))
