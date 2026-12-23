"""How long patients waited, from the moment they checked in."""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Appointment
from .schemas_visit import WaitingReportOut, WaitRow, WaitStats


def _stats(appts: Iterable[Appointment], column: str) -> WaitStats:
    """Visits without both times are left out: the patient skipped that step, or came
    before the times were kept."""
    minutes = [
        (getattr(a, column) - a.checked_in_at).total_seconds() / 60
        for a in appts
        if a.checked_in_at and getattr(a, column) and getattr(a, column) >= a.checked_in_at
    ]
    if not minutes:
        return WaitStats()
    return WaitStats(
        visits=len(minutes),
        average_minutes=round(sum(minutes) / len(minutes)),
        longest_minutes=round(max(minutes)),
    )


def _row(name: str, appts: list[Appointment]) -> WaitRow:
    return WaitRow(name=name, nurse=_stats(appts, "with_nurse_at"), doctor=_stats(appts, "with_doctor_at"))


def waiting_report(db: Session, practice_id: str, first: date, last: date) -> WaitingReportOut:
    tz = ZoneInfo(get_settings().practice_timezone)
    start = datetime.combine(first, time.min, tzinfo=tz).astimezone(timezone.utc)
    end = datetime.combine(last + timedelta(days=1), time.min, tzinfo=tz).astimezone(timezone.utc)
    appts = [
        a
        for a in db.scalars(
            select(Appointment).where(
                Appointment.practice_id == practice_id,
                Appointment.starts_at >= start,
                Appointment.starts_at < end,
                Appointment.checked_in_at.is_not(None),
            )
        )
        if a.with_nurse_at or a.with_doctor_at
    ]
    doctors, hours = defaultdict(list), defaultdict(list)
    for a in appts:
        doctors[a.practitioner_name or "No doctor chosen"].append(a)
        hours[f"{a.checked_in_at.astimezone(tz):%H}:00"].append(a)
    total = _row("", appts)
    return WaitingReportOut(
        from_day=first,
        to_day=last,
        nurse=total.nurse,
        doctor=total.doctor,
        by_doctor=[_row(name, doctors[name]) for name in sorted(doctors)],
        by_hour=[_row(name, hours[name]) for name in sorted(hours)],
    )
