"""Open appointment slots from practitioner working hours."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Appointment, AppointmentStatus, PractitionerSchedule

INACTIVE = (AppointmentStatus.cancelled, AppointmentStatus.no_show)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def open_slots(db: Session, practice_id: str, practitioner_id: str, day: date) -> list[datetime]:
    tz = ZoneInfo(get_settings().practice_timezone)
    schedules = db.scalars(select(PractitionerSchedule).where(
        PractitionerSchedule.practice_id == practice_id,
        PractitionerSchedule.practitioner_id == practitioner_id,
        PractitionerSchedule.weekday == day.weekday(),
    )).all()
    if not schedules:
        return []

    day_start = datetime.combine(day, datetime.min.time(), tzinfo=tz).astimezone(timezone.utc)
    booked = db.scalars(select(Appointment).where(
        Appointment.practitioner_id == practitioner_id,
        Appointment.starts_at >= day_start,
        Appointment.starts_at < day_start + timedelta(days=1),
        Appointment.status.not_in(INACTIVE),
    )).all()
    taken = [(_aware(a.starts_at), _aware(a.starts_at) + timedelta(minutes=a.duration_minutes))
             for a in booked]

    now = datetime.now(timezone.utc)
    slots = []
    for s in schedules:
        t = datetime.combine(day, s.start_time, tzinfo=tz)
        end = datetime.combine(day, s.end_time, tzinfo=tz)
        step = timedelta(minutes=s.slot_minutes)
        while t + step <= end:
            start_utc, end_utc = t.astimezone(timezone.utc), (t + step).astimezone(timezone.utc)
            clash = any(start_utc < b_end and end_utc > b_start for b_start, b_end in taken)
            if not clash and start_utc > now:
                slots.append(start_utc)
            t += step
    return sorted(slots)


def is_open(db: Session, practice_id: str, practitioner_id: str, starts_at: datetime) -> bool:
    tz = ZoneInfo(get_settings().practice_timezone)
    local_day = _aware(starts_at).astimezone(tz).date()
    return _aware(starts_at) in open_slots(db, practice_id, practitioner_id, local_day)
