"""Deadlines in the practice's working hours: four hours from Friday 16:00 is Monday morning."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import PractitionerSchedule, StaffUser
from .scheduling import closed_reason

OFFICE = (time(8), time(17))  # until the practice has set any doctor's hours
LOOK_AHEAD_DAYS = 31


def _open_times(
    db: Session, practice_id: str, day: date, schedules: list[PractitionerSchedule]
) -> list[tuple[time, time]]:
    """When at least one doctor works that day, without overlaps."""
    if not schedules:
        closed = day.weekday() > 4 or closed_reason(db, practice_id, None, day)
        return [] if closed else [OFFICE]
    working = [
        s
        for s in schedules
        if s.weekday == day.weekday() and not closed_reason(db, practice_id, s.practitioner_id, day)
    ]
    out: list[tuple[time, time]] = []
    for s in sorted(working, key=lambda s: s.start_time):
        if out and s.start_time <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], s.end_time))
        else:
            out.append((s.start_time, s.end_time))
    return out


def add_working_hours(db: Session, practice_id: str, start: datetime, hours: float) -> datetime:
    """The moment this many working hours after ``start``. A practice that is
    closed for the whole coming month gets a deadline at the end of it."""
    tz = ZoneInfo(get_settings().practice_timezone)
    schedules = list(
        db.scalars(
            select(PractitionerSchedule)
            .join(StaffUser, StaffUser.id == PractitionerSchedule.practitioner_id)
            .where(PractitionerSchedule.practice_id == practice_id, StaffUser.is_active.is_(True))
        )
    )
    left, now = timedelta(hours=hours), start.astimezone(tz)
    for n in range(LOOK_AHEAD_DAYS):
        day = now.date() + timedelta(days=n)
        for opens, closes in _open_times(db, practice_id, day, schedules):
            begin = max(datetime.combine(day, opens, tzinfo=tz), now)
            end = datetime.combine(day, closes, tzinfo=tz)
            if begin >= end:
                continue
            if left <= end - begin:
                return begin + left
            left -= end - begin
    return now + timedelta(days=LOOK_AHEAD_DAYS)
