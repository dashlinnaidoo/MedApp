"""Is this visit ready? Worked out from the live data each time, so it is never out of date.

``readiness(db, appt)`` gives one item for each thing a visit needs. Reception
sees the ones that aren't done, and gets one task per visit three days before.
"""

import importlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import documents as docs
from . import prepare
from .models import (
    Appointment,
    AppointmentStatus,
    BenefitCheck,
    BookingSource,
    Patient,
    Practice,
    SchemeRule,
    Task,
    VisitPrep,
)
from .scheduling import UPCOMING, local_day
from .services import WAITING, local_when
from .tasks import OPEN, READY_WITHIN, close_tasks, open_task

CHECK_LASTS = timedelta(days=30)
RUNS_OUT_SOON = timedelta(days=30)
ACTIVE = (*UPCOMING, *WAITING, AppointmentStatus.with_doctor)
DOCUMENT_NAMES = {
    "medical_aid_card": "Medical aid card",
    "prescription": "Prescription",
    "sick_note": "Sick note",
}


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    state: str  # done, missing, attention or not_needed
    detail: str
    # The staff website page where it is put right.
    fix_link: str


@dataclass(frozen=True)
class Readiness:
    ready: bool
    items: list[Item]


def _latest_check(db: Session, patient_id: str) -> BenefitCheck | None:
    try:
        claims = importlib.import_module("app.claims")
    except ImportError:
        return None
    return claims.latest_benefit_check(db, patient_id)


def _membership(p: Patient, check: BenefitCheck | None) -> tuple[str, str]:
    if not p.medical_aid_number:
        return "missing", "Add the member number"
    if check is not None and check.membership_status in ("suspended", "ended"):
        return "attention", f"The scheme says the membership is {check.membership_status}"
    if p.medical_aid_verified_at is None:
        return "missing", "Check the details against the card"
    return "done", f"Checked by {p.medical_aid_verified_by or 'the practice'}"


def _valid_until(p: Patient, appt: Appointment) -> tuple[str, str]:
    ends, day = p.medical_aid_valid_until, local_day(appt.starts_at)
    if ends is None:
        return "not_needed", "No end date on file"
    if ends < day:
        return "attention", f"Runs out on {ends:%d %b %Y}, before the visit"
    if ends <= day + RUNS_OUT_SOON:
        return "attention", f"Runs out soon, on {ends:%d %b %Y}"
    return "done", f"Until {ends:%d %b %Y}"


def _benefits(check: BenefitCheck | None, appt: Appointment) -> tuple[str, str]:
    if check is None:
        return "missing", "Ask the scheme what it covers"
    when = f"{local_day(check.checked_at):%d %b %Y}"
    if check.membership_status == "unknown":
        return "attention", f"The scheme couldn't confirm the membership on {when}"
    if check.authorisation_required and not check.authorisation_number:
        return "attention", "The scheme wants an authorisation number first"
    if check.checked_at < appt.starts_at - CHECK_LASTS:
        return "attention", f"Last checked on {when}. Please check again."
    return "done", f"Checked on {when}"


def _documents(db: Session, p: Patient) -> tuple[str, str]:
    rule = db.scalar(
        select(SchemeRule).where(
            SchemeRule.practice_id == p.practice_id,
            func.lower(SchemeRule.scheme) == (p.medical_aid_scheme or "").lower(),
        )
    )
    if rule is None or not rule.required_documents:
        return "not_needed", "The scheme asks for none"
    have = docs.active_for(db, [p.id])
    kinds, titles = {d.kind.value for d in have}, [d.title.lower() for d in have]
    lacking = [
        DOCUMENT_NAMES.get(name, name)
        for name in rule.required_documents
        if name not in kinds and not any(name.lower() in t for t in titles)
    ]
    return ("missing", f"Still needed: {', '.join(lacking)}") if lacking else ("done", "All scanned")


def _forms(db: Session, appt: Appointment) -> tuple[str, str]:
    forms = prepare.forms_for(db, appt)
    left = [f.title for f, answered in forms if answered is None]
    if not forms:
        return "not_needed", "No forms for this visit"
    return ("missing", f"Still to fill in: {', '.join(left)}") if left else ("done", "Filled in")


def _cost(db: Session, appt: Appointment, prep: VisitPrep | None) -> tuple[str, str]:
    price = prepare.cost(db, appt)
    if price is None:
        return "not_needed", "No price is set for this kind of visit"
    if prepare.cost_agreed(prep, price):
        return "done", "The patient agreed to the cost"
    if prep is not None and prep.cost_accepted_at:
        return "attention", "The price changed after the patient agreed"
    return "missing", "The patient hasn't agreed to the cost yet"


def readiness(db: Session, appt: Appointment) -> Readiness:
    db.flush()
    p = appt.patient
    prep = db.scalar(select(VisitPrep).where(VisitPrep.appointment_id == appt.id))
    steps, card = f"/getting-ready/{appt.id}", f"/patients/{p.id}#medical-aid"
    private = not p.medical_aid_scheme and not p.medical_aid_number
    check = None if private else _latest_check(db, p.id)

    def aid(state_and_detail) -> tuple[str, str]:
        return ("not_needed", "Private patient") if private else state_and_detail

    confirmed = prep is not None and prep.details_confirmed_at is not None
    consent = p.popia_consent_at is not None or (prep is not None and prep.consent_at is not None)
    found = [
        (
            "details",
            "Details",
            steps,
            ("done", "Confirmed") if confirmed else ("missing", "Not confirmed yet"),
        ),
        ("membership", "Medical aid", card, aid(_membership(p, check))),
        ("valid_until", "Medical aid end date", card, aid(_valid_until(p, appt))),
        (
            "dependant_code",
            "Dependant code",
            card,
            aid(("done", p.dependant_code) if p.dependant_code else ("missing", "It is on the card")),
        ),
        ("benefits", "Benefits", f"/patients/{p.id}#benefits", aid(_benefits(check, appt))),
        ("forms", "Forms", steps, _forms(db, appt)),
        ("consent", "Privacy consent", steps, ("done", "Given") if consent else ("missing", "Not given yet")),
        ("cost", "Cost", steps, _cost(db, appt, prep)),
        ("documents", "Documents", f"/patients/{p.id}", aid(_documents(db, p))),
    ]
    items = [Item(key, label, state, detail, link) for key, label, link, (state, detail) in found]
    return Readiness(ready=all(i.state in ("done", "not_needed") for i in items), items=items)


def to_do(result: Readiness) -> list[Item]:
    return [i for i in result.items if i.state in ("missing", "attention")]


# --- the task --------------------------------------------------------------------


def _key(appt: Appointment) -> str:
    return f"visit_ready:{appt.id}"


def _open_or_close(db: Session, appt: Appointment, actor: str = "system") -> str:
    """Bring the visit's task in line with what is missing. Returns the task's status."""
    result = readiness(db, appt)
    if result.ready:
        close_tasks(db, appt.practice_id, _key(appt), outcome="Everything is ready", actor=actor)
        return "done"
    open_task(
        db,
        appt.practice_id,
        "prepare_visit",
        f"Get {appt.patient_name} ready for {local_when(appt.starts_at)}",
        role="receptionist",
        dedupe_key=_key(appt),
        detail="\n".join(f"{i.label}: {i.detail}" for i in to_do(result)),
        due_at=appt.starts_at,
        patient_id=appt.patient_id,
        appointment_id=appt.id,
        link=f"/getting-ready/{appt.id}",
        created_by=actor,
    )
    return "open"


def refresh(db: Session, appt: Appointment, actor: str = "system") -> None:
    """Something changed for this visit: update its open task now instead of at the next
    run of the job. Never opens one. The caller commits."""
    is_open = db.scalar(
        select(Task.id).where(
            Task.practice_id == appt.practice_id, Task.dedupe_key == _key(appt), Task.status.in_(OPEN)
        )
    )
    if is_open:
        _open_or_close(db, appt, actor)


def refresh_patient(db: Session, patient: Patient, actor: str = "system") -> None:
    """The same for all of a patient's coming visits, e.g. after their medical aid is checked."""
    for appt in db.scalars(
        select(Appointment).where(Appointment.patient_id == patient.id, Appointment.status.in_(ACTIVE))
    ).all():
        refresh(db, appt, actor)


def coming_visits(db: Session, practice_id: str, now: datetime, within: timedelta) -> list[Appointment]:
    """Including today's, until the doctor has finished."""
    return list(
        db.scalars(
            select(Appointment)
            .where(
                Appointment.practice_id == practice_id,
                Appointment.starts_at >= now - timedelta(hours=12),
                Appointment.starts_at <= now + within,
                Appointment.status.in_(ACTIVE),
            )
            .order_by(Appointment.starts_at)
        )
    )


def run(db: Session, now: datetime | None = None) -> int:
    """Timed job: one task for each visit in the next three days that isn't ready. A task
    somebody cancelled stays cancelled. Walk-ins are here already, so they don't get one."""
    now = now or datetime.now(timezone.utc)
    changed = 0
    for practice_id in db.scalars(select(Practice.id)).all():
        rows = db.execute(
            select(Task.dedupe_key, Task.status).where(
                Task.practice_id == practice_id, Task.dedupe_key.startswith("visit_ready:")
            )
        ).all()
        was_open = {key for key, status in rows if status in OPEN}
        dismissed = {key for key, status in rows if status == "cancelled"}
        coming = set()
        for appt in coming_visits(db, practice_id, now, READY_WITHIN):
            key = _key(appt)
            if appt.source == BookingSource.walk_in or key in dismissed:
                continue
            coming.add(key)
            changed += _open_or_close(db, appt) != ("open" if key in was_open else "done")
        for key in was_open - coming:
            changed += close_tasks(db, practice_id, key, outcome="No longer needed")
        db.commit()
    return changed
