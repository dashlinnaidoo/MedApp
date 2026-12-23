"""Timed jobs. The API runs them by itself (see ``start_thread``), so nothing
needs to be scheduled. To add one, put it in ``JOBS``.

A job is a function ``fn(db, now) -> int`` that covers every practice, commits
its own work and returns how much it did. It must be safe to run twice.

To run one by hand:

    python -m app.jobs reminders      # now, even if it isn't due
    python -m app.jobs all            # every job
"""

import logging
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from . import delays, followups, limits, readiness, waitlist
from .calendar import calendar_url
from .claims import follow_up_claims
from .config import get_settings
from .db import SessionLocal
from .models import Appointment, AppointmentStatus, JobRun
from .notifications import notify_patient
from .scheduling import must_move
from .services import local_when
from .tasks import escalate_overdue, sweep_tasks

log = logging.getLogger(__name__)


def _mark(db: Session, appt: Appointment, column, now: datetime) -> bool:
    """Claim one reminder, so two runs at once can't both send it."""
    claimed = db.execute(update(Appointment).where(Appointment.id == appt.id, column.is_(None))
                         .values({column: now}).execution_options(synchronize_session=False))
    if claimed.rowcount == 1:
        setattr(appt, column.key, now)
    return claimed.rowcount == 1


def send_reminders(db: Session, now: datetime | None = None) -> int:
    """Remind patients a week before and again a day before their appointment.

    Each reminder goes once. The week reminder is skipped when the booking was
    made less than two days ahead, since the day-before reminder follows soon.
    Both carry a link that adds the appointment to the phone's calendar.
    Bookings at a time the doctor has since closed get none: nobody should be told
    to come in. Reception sees them under "Bookings to move".
    """
    now = now or datetime.now(timezone.utc)
    upcoming = (AppointmentStatus.booked, AppointmentStatus.confirmed)
    sent = 0

    week = db.scalars(select(Appointment).where(
        Appointment.starts_at > now + timedelta(days=2),
        Appointment.starts_at <= now + timedelta(days=7),
        Appointment.status.in_(upcoming),
        Appointment.reminder_week_sent_at.is_(None),
    )).all()
    for a in week:
        if must_move(db, a) or not _mark(db, a, Appointment.reminder_week_sent_at, now):
            continue
        notify_patient(db, a.patient, "Appointment reminder", (
            f"Reminder: your appointment is next week, {local_when(a.starts_at)}. Ref {a.reference}. "
            f"Add it to your calendar: {calendar_url(a.id)} "
            "Please check your medical aid details in the app are up to date."),
            {"type": "appointment", "appointment_id": a.id})
        sent += 1

    day = db.scalars(select(Appointment).where(
        Appointment.starts_at > now,
        Appointment.starts_at <= now + timedelta(hours=24),
        Appointment.status.in_(upcoming),
        Appointment.reminder_sent_at.is_(None),
    )).all()
    tz = ZoneInfo(get_settings().practice_timezone)
    for a in day:
        if must_move(db, a) or not _mark(db, a, Appointment.reminder_sent_at, now):
            continue
        same_day = a.starts_at.astimezone(tz).date() == now.astimezone(tz).date()
        day_word = "today" if same_day else "tomorrow"
        notify_patient(db, a.patient, "Appointment reminder", (
            f"Reminder: your appointment is {day_word}, {local_when(a.starts_at)}. Ref {a.reference}. "
            "Please confirm in the app or on the website that you are coming. "
            "When you arrive, check in on the app or at reception. "
            f"Calendar: {calendar_url(a.id)} Call the practice if you can't make it."),
            {"type": "appointment", "appointment_id": a.id})
        # A booking made for tomorrow doesn't need a week reminder later.
        a.reminder_week_sent_at = a.reminder_week_sent_at or now
        sent += 1
    db.commit()
    return sent


@dataclass(frozen=True)
class Job:
    fn: Callable[[Session, datetime], int]
    every: timedelta


JOBS: dict[str, Job] = {
    # Sweeping before escalating: work that sorted itself out isn't raised with the manager.
    "reminders": Job(send_reminders, timedelta(minutes=15)),
    "sweep_tasks": Job(sweep_tasks, timedelta(minutes=15)),
    "claims_follow_up": Job(follow_up_claims, timedelta(minutes=15)),
    "escalate_overdue": Job(escalate_overdue, timedelta(minutes=15)),
    "readiness": Job(readiness.run, timedelta(minutes=15)),
    "delays": Job(delays.run, timedelta(minutes=5)),
    "waitlist": Job(waitlist.run, timedelta(minutes=1)),
    "tidy_attempts": Job(limits.tidy_attempts, timedelta(days=1)),
    "followups": Job(followups.run, timedelta(hours=1)),
}
# After an error, don't wait for the job's next turn, which may be tomorrow.
RETRY_AFTER = timedelta(minutes=5)
# A job this long without finishing was cut off, e.g. the server was restarted.
STUCK_AFTER = timedelta(hours=1)


def _claim(db: Session, name: str, every: timedelta, now: datetime, force: bool) -> bool:
    """Mark the job as started, if it is due. The database lets one server do this."""
    dialect = {"sqlite": sqlite, "postgresql": postgresql}[db.get_bind().dialect.name]
    db.execute(dialect.insert(JobRun).values(name=name).on_conflict_do_nothing())
    started, finished = JobRun.last_started_at, JobRun.last_finished_at
    due = or_(
        started.is_(None),
        and_(finished >= started, or_(started <= now - every,
                                      and_(JobRun.last_error.is_not(None), started <= now - RETRY_AFTER))),
        started <= now - max(every, STUCK_AFTER),
    )
    stmt = update(JobRun).where(JobRun.name == name)
    if not force:
        stmt = stmt.where(due)
    claimed = db.execute(stmt.values(last_started_at=now, last_finished_at=None)
                         .execution_options(synchronize_session=False))
    db.commit()
    return claimed.rowcount == 1


def _describe(e: Exception) -> str:
    # A database error's full text can contain a patient's details.
    return f"{type(e).__name__}: {getattr(e, 'orig', None) or e}"[:1000]


def run_job(name: str, now: datetime | None = None, *, force: bool = False) -> int | None:
    """Run one job if it is due. None means it wasn't, or that it failed."""
    now = now or datetime.now(timezone.utc)
    job = JOBS[name]
    with SessionLocal() as db:
        if not _claim(db, name, job.every, now, force):
            return None
    clock, result, error = time.monotonic(), None, None
    try:
        with SessionLocal() as db:
            result = job.fn(db, now)
    except Exception as e:
        log.error("Job %s failed: %s", name, _describe(e))
        error = _describe(e)
    with SessionLocal() as db:
        db.execute(update(JobRun).where(JobRun.name == name).values(
            last_finished_at=now + timedelta(seconds=time.monotonic() - clock), last_error=error))
        db.commit()
    return result


def run_due(now: datetime | None = None) -> dict[str, int]:
    """Run every job whose time has come, and say what each did. One that fails
    is written down in ``job_runs`` and tried again; the others still run."""
    done = {}
    for name in list(JOBS):
        try:
            result = run_job(name, now)
        except Exception as e:  # the database itself is unreachable
            log.error("Job %s could not start: %s", name, _describe(e))
            continue
        if result is not None:
            done[name] = result
    return done


def start_thread(every_seconds: float = 60) -> Callable[[], None]:
    """Check for due jobs every minute, beside the API. Returns a function that stops it."""
    stopping = threading.Event()

    def loop() -> None:
        while not stopping.is_set():
            run_due()
            stopping.wait(every_seconds)

    thread = threading.Thread(target=loop, name="jobs", daemon=True)
    thread.start()

    def stop() -> None:
        stopping.set()
        thread.join(timeout=10)

    return stop


def main(argv: list[str]) -> None:
    what = argv[1] if len(argv) == 2 else ""
    names = list(JOBS) if what == "all" else [what]
    if names[0] not in JOBS:
        print(__doc__)
        return
    done = {name: run_job(name, force=True) for name in names}
    for name, n in done.items():
        print(f"{name}: {n}" if n is not None else f"{name}: failed. The reason is in the job_runs table.")
    if None in done.values():
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv)
