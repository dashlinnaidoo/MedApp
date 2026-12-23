"""The waiting list: when a time opens up, it is offered to the first person it suits.

One person at a time has 30 minutes to take it; then it goes to the next. The
time isn't held meanwhile, so reception can still give it away, and ``accept``
checks again before booking. A time that opens at night is offered in the morning.

Locks are always taken in the order calendar, patient, offer, so people taking
times at the same moment wait for each other instead of getting stuck.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from . import audit, visit_types
from .after_commit import after_commit
from .config import get_settings
from .models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    OpenedTime,
    Patient,
    StaffUser,
    WaitlistEntry,
    WaitlistOffer,
)
from .notifications import notify_patient
from .realtime import hub
from .scheduling import UPCOMING, is_open, local_day, other_visit, slot_length
from .sending import OFFERS, within
from .services import local_when, reserve_calendar, reserve_patient

ANSWER_WITHIN = timedelta(minutes=30)
# Closer to the visit than this, nobody could get here in time.
TOO_LATE = timedelta(minutes=60)
ACTIVE = ("waiting", "offered")


def _local(dt: datetime) -> datetime:
    return dt.astimezone(ZoneInfo(get_settings().practice_timezone))


def _tell_screens(db: Session, practice_id: str) -> None:
    after_commit(
        db,
        lambda: hub.notify(practice_id, {"type": "waitlist.changed"}),
        once=f"waitlist:{practice_id}",
    )


def _set(db: Session, row: WaitlistEntry | WaitlistOffer, was: str, to: str) -> bool:
    """Change the status only if nobody else has already."""
    model = type(row)
    changed = db.execute(
        update(model)
        .where(model.id == row.id, model.status == was)
        .values(status=to)
        .execution_options(synchronize_session=False)
    )
    db.refresh(row)
    return changed.rowcount == 1


def length_for(db: Session, entry: WaitlistEntry, practitioner_id: str, starts_at: datetime) -> int:
    return visit_types.minutes_for(db, entry.practice_id, entry.visit_type) or slot_length(
        db, entry.practice_id, practitioner_id, starts_at
    )


def still_open(db: Session, offer: WaitlistOffer) -> bool:
    return is_open(db, offer.practice_id, offer.practitioner_id, offer.starts_at, offer.duration_minutes)


def _suits(
    db: Session, entry: WaitlistEntry, practitioner_id: str, starts_at: datetime, minutes: int
) -> bool:
    morning = _local(starts_at).hour < 12
    if entry.part_of_day not in ("any", "morning" if morning else "afternoon"):
        return False
    need = length_for(db, entry, practitioner_id, starts_at)
    if need > minutes or not is_open(db, entry.practice_id, practitioner_id, starts_at, need):
        return False
    if other_visit(db, entry.patient_id, starts_at, need) is not None:
        return False
    asked_before = db.scalar(
        select(WaitlistOffer.id)
        .where(
            WaitlistOffer.entry_id == entry.id,
            WaitlistOffer.practitioner_id == practitioner_id,
            WaitlistOffer.starts_at == starts_at,
        )
        .limit(1)
    )
    gave_it_up = db.scalar(
        select(Appointment.id)
        .where(
            Appointment.patient_id == entry.patient_id,
            Appointment.practitioner_id == practitioner_id,
            Appointment.starts_at == starts_at,
            Appointment.status == AppointmentStatus.cancelled,
        )
        .limit(1)
    )
    return asked_before is None and gave_it_up is None


def offer_slot(
    db: Session,
    practitioner_id: str,
    starts_at: datetime,
    minutes: int,
    *,
    now: datetime | None = None,
    not_to: str | None = None,
) -> WaitlistOffer | None:
    """Offer an opened time to the first waiting patient it suits, except ``not_to``,
    who just moved away from it. At night it is kept until morning. The caller commits."""
    now = now or datetime.now(timezone.utc)
    starts_at = starts_at.astimezone(timezone.utc)
    if starts_at < now + TOO_LATE:
        return None
    db.flush()
    reserve_calendar(db, practitioner_id)
    doctor = db.get(StaffUser, practitioner_id)
    if not within(now, *OFFERS):
        _keep_for_morning(db, doctor, starts_at, minutes, not_to)
        return None
    open_offers = db.scalars(
        select(WaitlistOffer).where(
            WaitlistOffer.practitioner_id == practitioner_id,
            WaitlistOffer.status == "open",
            WaitlistOffer.starts_at < starts_at + timedelta(minutes=minutes),
            WaitlistOffer.starts_at > starts_at - timedelta(hours=5),
        )
    )
    if any(o.starts_at + timedelta(minutes=o.duration_minutes) > starts_at for o in open_offers):
        return None
    day = local_day(starts_at)
    waiting = db.scalars(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.practice_id == doctor.practice_id,
            WaitlistEntry.status == "waiting",
            WaitlistEntry.from_day <= day,
            WaitlistEntry.to_day >= day,
            WaitlistEntry.patient_id != (not_to or ""),
            or_(WaitlistEntry.practitioner_id.is_(None), WaitlistEntry.practitioner_id == practitioner_id),
        )
        .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
    ).all()
    for entry in waiting:
        if not _suits(db, entry, practitioner_id, starts_at, minutes) or not _set(
            db, entry, "waiting", "offered"
        ):
            continue
        offer = WaitlistOffer(
            practice_id=entry.practice_id,
            entry_id=entry.id,
            practitioner_id=practitioner_id,
            starts_at=starts_at,
            duration_minutes=length_for(db, entry, practitioner_id, starts_at),
            expires_at=min(now + ANSWER_WITHIN, starts_at),
        )
        db.add(offer)
        db.flush()
        notify_patient(
            db,
            db.get(Patient, entry.patient_id),
            "A time has opened",
            f"You can now have {local_when(starts_at)}. Take it in the app or on the website before "
            f"{_local(offer.expires_at):%H:%M}, or phone us. After that it goes to the next person.",
            {"type": "waitlist", "offer_id": offer.id},
        )
        _tell_screens(db, entry.practice_id)
        return offer
    return None


def _keep_for_morning(
    db: Session, doctor: StaffUser, starts_at: datetime, minutes: int, not_to: str | None
) -> None:
    """The doctor's calendar is locked, so the same time can't be added twice."""
    kept = db.scalar(
        select(OpenedTime).where(OpenedTime.practitioner_id == doctor.id, OpenedTime.starts_at == starts_at)
    )
    if kept is None:
        kept = OpenedTime(practice_id=doctor.practice_id, practitioner_id=doctor.id, starts_at=starts_at)
        db.add(kept)
    kept.minutes, kept.not_to = minutes, not_to
    db.flush()


def _offer_kept(db: Session, now: datetime) -> int:
    """In the morning, offer what opened during the night, if it is still free and far enough ahead."""
    made = 0
    for kept in db.scalars(select(OpenedTime).order_by(OpenedTime.starts_at, OpenedTime.id)).all():
        reserve_calendar(db, kept.practitioner_id)
        db.delete(kept)
        offer = offer_slot(
            db, kept.practitioner_id, kept.starts_at, kept.minutes, now=now, not_to=kept.not_to
        )
        made += offer is not None
        db.commit()
    return made


def _end(db: Session, offer: WaitlistOffer, how: str) -> bool:
    """Close an open offer and put the patient back in line."""
    if not _set(db, offer, "open", how):
        return False
    _set(db, db.get(WaitlistEntry, offer.entry_id), "offered", "waiting")
    _tell_screens(db, offer.practice_id)
    return True


def _booked_from(db: Session, offer: WaitlistOffer, entry: WaitlistEntry) -> Appointment | None:
    return db.scalar(
        select(Appointment).where(
            Appointment.patient_id == entry.patient_id,
            Appointment.practitioner_id == offer.practitioner_id,
            Appointment.starts_at == offer.starts_at,
            Appointment.status.in_(UPCOMING),
        )
    )


def accept(db: Session, offer: WaitlistOffer, actor: str, source: BookingSource) -> Appointment:
    """Book the offered time. If someone else has it, the patient keeps their place
    in line (saved here) and is told so. Otherwise the caller commits."""
    from .routers.appointments import create_appointment  # that module offers freed times to us

    reserve_calendar(db, offer.practitioner_id)
    entry = db.get(WaitlistEntry, offer.entry_id)
    reserve_patient(db, entry.patient_id)
    db.refresh(offer)
    if offer.status == "accepted" and (made := _booked_from(db, offer, entry)) is not None:
        return made  # a second tap
    if offer.status != "open" or offer.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(
            409,
            "This offer has run out. If you are still on the waiting list, we'll "
            "let you know when another time opens.",
        )
    if not still_open(db, offer):
        _end(db, offer, "expired")
        db.commit()
        raise HTTPException(409, "Sorry, that time has just been taken. You are still on the waiting list.")
    appt = create_appointment(
        db,
        offer.practice_id,
        db.get(Patient, entry.patient_id),
        starts_at=offer.starts_at,
        duration_minutes=offer.duration_minutes,
        consultation_type=entry.visit_type or "General consultation",
        practitioner_id=offer.practitioner_id,
        source=source,
    )
    _set(db, offer, "open", "accepted")
    _set(db, entry, "offered", "booked")
    audit.record(
        db,
        practice_id=offer.practice_id,
        actor=actor,
        action="create",
        entity="appointment",
        entity_id=appt.id,
        detail={"from_waiting_list": entry.id},
    )
    _tell_screens(db, offer.practice_id)
    return appt


def decline(db: Session, offer: WaitlistOffer, actor: str) -> None:
    """The patient keeps their place for other times. The caller commits."""
    reserve_calendar(db, offer.practitioner_id)
    if _end(db, offer, "declined"):
        audit.record(
            db,
            practice_id=offer.practice_id,
            actor=actor,
            action="decline",
            entity="waitlist_offer",
            entity_id=offer.id,
        )
        offer_slot(db, offer.practitioner_id, offer.starts_at, offer.duration_minutes)


def leave(db: Session, entry: WaitlistEntry, actor: str) -> None:
    """Take a patient off the list, and pass on what they were being offered. The caller commits."""
    offer = open_offer(db, entry)
    if offer is not None:
        reserve_calendar(db, offer.practitioner_id)
        _set(db, offer, "open", "declined")
    left = db.execute(
        update(WaitlistEntry)
        .where(WaitlistEntry.id == entry.id, WaitlistEntry.status.in_(ACTIVE))
        .values(status="cancelled")
        .execution_options(synchronize_session=False)
    )
    db.refresh(entry)
    if left.rowcount != 1:
        return
    audit.record(
        db,
        practice_id=entry.practice_id,
        actor=actor,
        action="cancel",
        entity="waitlist_entry",
        entity_id=entry.id,
    )
    _tell_screens(db, entry.practice_id)
    if offer is not None:
        offer_slot(db, offer.practitioner_id, offer.starts_at, offer.duration_minutes)


def join(db: Session, patient: Patient, actor: str, **wish) -> WaitlistEntry:
    """Asking twice for the same thing gives the same place in line. The caller commits."""
    reserve_patient(db, patient.id)
    same = db.scalar(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.patient_id == patient.id,
            WaitlistEntry.status.in_(ACTIVE),
            *(getattr(WaitlistEntry, k) == v for k, v in wish.items()),
        )
        .limit(1)
    )
    if same is not None:
        return same
    entry = WaitlistEntry(practice_id=patient.practice_id, patient_id=patient.id, **wish)
    db.add(entry)
    db.flush()
    audit.record(
        db,
        practice_id=patient.practice_id,
        actor=actor,
        action="create",
        entity="waitlist_entry",
        entity_id=entry.id,
    )
    _tell_screens(db, patient.practice_id)
    return entry


def open_offer(db: Session, entry: WaitlistEntry) -> WaitlistOffer | None:
    return db.scalar(
        select(WaitlistOffer)
        .where(WaitlistOffer.entry_id == entry.id, WaitlistOffer.status == "open")
        .limit(1)
    )


def run(db: Session, now: datetime | None = None) -> int:
    """Timed job: end offers nobody answered, or whose time is gone, and offer the
    time to the next person. Saves after each one, so no calendar stays locked."""
    now = now or datetime.now(timezone.utc)
    done = 0
    offers = db.scalars(select(WaitlistOffer).where(WaitlistOffer.status == "open")).all()
    for offer in offers:
        gone = not still_open(db, offer)
        if offer.expires_at > now and not gone:
            continue
        reserve_calendar(db, offer.practitioner_id)
        if _end(db, offer, "expired"):
            done += 1
            if not gone:
                offer_slot(db, offer.practitioner_id, offer.starts_at, offer.duration_minutes, now=now)
        db.commit()
    if within(now, *OFFERS):
        done += _offer_kept(db, now)
    old = db.scalars(
        select(WaitlistEntry).where(WaitlistEntry.status == "waiting", WaitlistEntry.to_day < local_day(now))
    ).all()
    for entry in old:
        if _set(db, entry, "waiting", "expired"):
            _tell_screens(db, entry.practice_id)
    db.commit()
    return done
