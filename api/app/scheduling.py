"""Open appointment slots from practitioner working hours."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .config import get_settings
from .holidays import holiday_name
from .models import Appointment, AppointmentStatus, DayOff, PractitionerSchedule, StaffUser, UrgentSlot

INACTIVE = (AppointmentStatus.cancelled, AppointmentStatus.no_show)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


DAY_NAMES = ("Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays")
UPCOMING = (AppointmentStatus.booked, AppointmentStatus.confirmed)


def local_day(dt: datetime) -> date:
    return _aware(dt).astimezone(ZoneInfo(get_settings().practice_timezone)).date()


def days_off(db: Session, practice_id: str, practitioner_id: str | None, from_day: date,
             to_day: date | None = None) -> list[DayOff]:
    """The doctor's days off and the practice's closed days that touch the period."""
    stmt = select(DayOff).where(
        DayOff.practice_id == practice_id, DayOff.last_day >= from_day,
        or_(DayOff.practitioner_id.is_(None), DayOff.practitioner_id == practitioner_id))
    if to_day is not None:
        stmt = stmt.where(DayOff.first_day <= to_day)
    return list(db.scalars(stmt.order_by(DayOff.first_day)))


def away_reason(db: Session, practice_id: str, practitioner_id: str | None, day: date) -> str | None:
    """The practice is closed or the doctor is off that day. Worded for patients."""
    off = days_off(db, practice_id, practitioner_id, day, day)
    if any(o.practitioner_id is None for o in off):
        return "The practice is closed on this day."
    doc = db.get(StaffUser, practitioner_id) if practitioner_id else None
    if doc is not None and not doc.is_active:
        return f"{doc.full_name} no longer sees patients here."
    if off:
        return f"{doc.full_name if doc else 'The doctor'} is away on this day."
    return None


def closed_reason(db: Session, practice_id: str, practitioner_id: str | None, day: date) -> str | None:
    """Why no one can be booked that day: away, closed or a public holiday."""
    away = away_reason(db, practice_id, practitioner_id, day)
    if away:
        return away
    holiday = holiday_name(day)
    if holiday:
        doc = db.get(StaffUser, practitioner_id) if practitioner_id else None
        if doc is None or not doc.works_public_holidays:
            return f"This day is a public holiday: {holiday}."
    return None


def why_no_times(db: Session, practice_id: str, practitioner_id: str, day: date) -> str | None:
    """Like closed_reason, and also says when the doctor doesn't work that weekday."""
    reason = closed_reason(db, practice_id, practitioner_id, day)
    if reason or _blocks(db, practice_id, practitioner_id, day):
        return reason
    doc = db.get(StaffUser, practitioner_id)
    return f"{doc.full_name if doc else 'The doctor'} doesn't work on {DAY_NAMES[day.weekday()]}."


def bookings_to_move(db: Session, practice_id: str, practitioner_id: str | None = None,
                     now: datetime | None = None) -> list[Appointment]:
    """Patients still booked at a time the doctor has since closed."""
    stmt = select(Appointment).where(
        Appointment.practice_id == practice_id, Appointment.status.in_(UPCOMING),
        Appointment.starts_at > (now or datetime.now(timezone.utc))).order_by(Appointment.starts_at)
    if practitioner_id:
        stmt = stmt.where(Appointment.practitioner_id == practitioner_id)
    return [a for a in db.scalars(stmt) if must_move(db, a)]


def must_move(db: Session, a: Appointment) -> bool:
    """The day is closed, or the doctor no longer works at that time."""
    if closed_reason(db, a.practice_id, a.practitioner_id, local_day(a.starts_at)):
        return True
    if not a.practitioner_id:
        return False
    at = _aware(a.starts_at).astimezone(ZoneInfo(get_settings().practice_timezone))
    return not any(b.start_time <= at.time() < b.end_time
                   for b in _blocks(db, a.practice_id, a.practitioner_id, at.date()))


def other_visit(db: Session, patient_id: str, starts_at: datetime, minutes: int,
                ignore_id: str | None = None) -> Appointment | None:
    """A booking this patient already has at the same time, with any doctor."""
    start, end = _aware(starts_at), _aware(starts_at) + timedelta(minutes=minutes)
    rows = db.scalars(select(Appointment).where(
        Appointment.patient_id == patient_id, Appointment.status.in_(UPCOMING),
        Appointment.starts_at < end, Appointment.starts_at > start - timedelta(hours=5)))
    return next((a for a in rows if a.id != ignore_id
                 and _aware(a.starts_at) + timedelta(minutes=a.duration_minutes) > start), None)


def _blocks(db: Session, practice_id: str, practitioner_id: str, day: date) -> list[PractitionerSchedule]:
    return list(db.scalars(select(PractitionerSchedule).where(
        PractitionerSchedule.practice_id == practice_id,
        PractitionerSchedule.practitioner_id == practitioner_id,
        PractitionerSchedule.weekday == day.weekday(),
    )))


def slot_length(db: Session, practice_id: str, practitioner_id: str | None, starts_at: datetime) -> int:
    """How long a visit is in the doctor's calendar at that time."""
    if practitioner_id:
        at = _aware(starts_at).astimezone(ZoneInfo(get_settings().practice_timezone))
        for b in _blocks(db, practice_id, practitioner_id, at.date()):
            if b.start_time <= at.time() < b.end_time:
                return b.slot_minutes
    return 15


def _kept_for_urgent(db: Session, practitioner_id: str, day: date) -> list[tuple[datetime, datetime]]:
    tz = ZoneInfo(get_settings().practice_timezone)
    rows = db.scalars(select(UrgentSlot).where(
        UrgentSlot.practitioner_id == practitioner_id, UrgentSlot.weekday == day.weekday()))
    starts = [(datetime.combine(day, u.start_time, tzinfo=tz).astimezone(timezone.utc), u.minutes)
              for u in rows]
    return [(s, s + timedelta(minutes=m)) for s, m in starts]


def open_slots(db: Session, practice_id: str, practitioner_id: str, day: date, minutes: int | None = None,
               include_urgent: bool = False, ignore_id: str | None = None) -> list[datetime]:
    """Times a visit of this length can start (without ``minutes``, the doctor's own
    visit length). Times kept for urgent visits are left out unless asked for.
    ``ignore_id`` is a booking being moved, whose own time counts as free."""
    tz = ZoneInfo(get_settings().practice_timezone)
    schedules = _blocks(db, practice_id, practitioner_id, day)
    if not schedules or closed_reason(db, practice_id, practitioner_id, day):
        return []

    day_start = datetime.combine(day, datetime.min.time(), tzinfo=tz).astimezone(timezone.utc)
    booked = db.scalars(select(Appointment).where(
        Appointment.practitioner_id == practitioner_id,
        Appointment.starts_at >= day_start,
        Appointment.starts_at < day_start + timedelta(days=1),
        Appointment.status.not_in(INACTIVE),
    )).all()
    taken = [(_aware(a.starts_at), _aware(a.starts_at) + timedelta(minutes=a.duration_minutes))
             for a in booked if a.id != ignore_id]
    if not include_urgent:
        taken += _kept_for_urgent(db, practitioner_id, day)

    now = datetime.now(timezone.utc)
    slots = []
    for s in schedules:
        t = datetime.combine(day, s.start_time, tzinfo=tz)
        end = datetime.combine(day, s.end_time, tzinfo=tz)
        step = timedelta(minutes=s.slot_minutes)
        length = timedelta(minutes=minutes) if minutes else step
        while t + length <= end:
            start_utc, end_utc = t.astimezone(timezone.utc), (t + length).astimezone(timezone.utc)
            clash = any(start_utc < b_end and end_utc > b_start for b_start, b_end in taken)
            if not clash and start_utc > now:
                slots.append(start_utc)
            t += step
    return sorted(slots)


def is_open(db: Session, practice_id: str, practitioner_id: str, starts_at: datetime,
            minutes: int | None = None, include_urgent: bool = False, ignore_id: str | None = None) -> bool:
    return _aware(starts_at) in open_slots(db, practice_id, practitioner_id, local_day(starts_at), minutes,
                                           include_urgent, ignore_id)
