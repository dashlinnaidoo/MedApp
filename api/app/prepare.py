"""Getting a patient ready before the visit: details, forms, privacy consent and cost.

The patient does this in the app or on the patient website, or from a link in a
message without signing in. Reception can do it with someone who has no phone.
All of them go through the functions here, on one ``VisitPrep`` per visit.
"""

import hashlib
import importlib
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from . import audit, visit_types
from .config import get_settings
from .models import (
    Appointment,
    AppointmentStatus,
    Consultation,
    ConsultationStatus,
    ContactChannel,
    FormResponse,
    Patient,
    PatientDevice,
    PracticeForm,
    VisitPrep,
)
from .phone import normalise_za_mobile
from .scheduling import UPCOMING
from .services import WAITING, day_bounds

MAX_TRIES = 5
ANSWERS_LAST = timedelta(days=365)
RESEND_AFTER = timedelta(minutes=1)
OVER = (
    "This visit is over or was cancelled, so there is nothing to get ready. "
    "Please phone the practice if you need help."
)


def for_visit(db: Session, appt: Appointment) -> VisitPrep:
    """The visit's checklist, made the first time somebody needs it."""
    dialect = {"sqlite": sqlite, "postgresql": postgresql}[db.get_bind().dialect.name]
    prep = db.scalar(select(VisitPrep).where(VisitPrep.appointment_id == appt.id))
    if prep is None:
        db.flush()
        db.execute(
            dialect.insert(VisitPrep)
            .values(id=str(uuid.uuid4()), practice_id=appt.practice_id, appointment_id=appt.id, attempts=0)
            .on_conflict_do_nothing(index_elements=[VisitPrep.appointment_id])
        )
        prep = db.scalar(select(VisitPrep).where(VisitPrep.appointment_id == appt.id))
    return prep


def is_over(appt: Appointment) -> bool:
    return appt.status not in (*UPCOMING, *WAITING, AppointmentStatus.with_doctor) or day_bounds(
        appt.starts_at
    )[1] < datetime.now(timezone.utc)


def carry_over(db: Session, old: Appointment, new: Appointment) -> bool:
    """Reception moved the booking: what the patient finished, and their link, move with it."""
    db.flush()
    moved = db.execute(
        update(VisitPrep)
        .where(VisitPrep.appointment_id == old.id)
        .values(appointment_id=new.id)
        .execution_options(synchronize_session=False)
    )
    db.execute(
        update(FormResponse)
        .where(FormResponse.appointment_id == old.id)
        .values(appointment_id=new.id)
        .execution_options(synchronize_session=False)
    )
    db.expire_all()
    return moved.rowcount == 1


# --- the link ------------------------------------------------------------------


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_link(db: Session, appt: Appointment) -> str:
    """Make a link that opens this visit's steps. Earlier links stop working."""
    token = secrets.token_urlsafe(32)
    prep = for_visit(db, appt)
    prep.token_hash, prep.link_sent_at, prep.attempts = _hash(token), datetime.now(timezone.utc), 0
    db.flush()
    return f"{get_settings().public_web_url.rstrip('/')}/prepare/{token}"


def claim_link(db: Session, appt: Appointment) -> bool:
    """False when a link went out a moment ago, so a double tap sends one message."""
    now = datetime.now(timezone.utc)
    claimed = db.execute(
        update(VisitPrep)
        .where(
            VisitPrep.id == for_visit(db, appt).id,
            or_(
                VisitPrep.link_sent_at.is_(None),
                VisitPrep.link_sent_at < now - RESEND_AFTER,
                VisitPrep.attempts >= MAX_TRIES,  # blocked, so they need a new one now
            ),
        )
        .values(link_sent_at=now)
        .execution_options(synchronize_session=False)
    )
    return claimed.rowcount == 1


def can_get_link(db: Session, patient: Patient) -> bool:
    """Somebody's phone or email reaches this patient."""
    from .notifications import _usual_channel

    guardian = db.get(Patient, patient.guardian_patient_id) if patient.guardian_patient_id else None
    channel, to = _usual_channel(patient, guardian)
    if channel == ContactChannel.in_person:
        return False
    return (
        bool(to)
        or db.scalar(
            select(PatientDevice.id).where(PatientDevice.patient_id == (guardian or patient).id).limit(1)
        )
        is not None
    )


def by_token(db: Session, token: str) -> tuple[VisitPrep, Appointment]:
    prep = db.scalar(select(VisitPrep).where(VisitPrep.token_hash == _hash(token)))
    if prep is None:
        raise HTTPException(404, "We can't find this link. Please use the newest one, or phone the practice.")
    appt = db.get(Appointment, prep.appointment_id)
    if is_over(appt):
        raise HTTPException(410, OVER)
    return prep, appt


def check_birth_date(db: Session, prep: VisitPrep, appt: Appointment, born: date) -> None:
    """Counts the try before looking, so many tries at once can't get past the limit. Saves the count."""
    tries = func.coalesce(VisitPrep.attempts, 0)
    counted = db.execute(
        update(VisitPrep)
        .where(VisitPrep.id == prep.id, tries < MAX_TRIES)
        .values(attempts=tries + 1)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.refresh(prep)
    if counted.rowcount == 1 and born == appt.patient.date_of_birth:
        prep.attempts = 0
        db.commit()
        return
    left = MAX_TRIES - prep.attempts
    if left <= 0:
        raise HTTPException(429, "Too many wrong dates of birth. Please phone the practice for a new link.")
    raise HTTPException(
        403,
        f"That isn't the patient's date of birth. {left} {'try' if left == 1 else 'tries'} left.",
    )


# --- forms ---------------------------------------------------------------------


def _is_new(db: Session, appt: Appointment) -> bool:
    seen = db.scalar(
        select(Appointment.id)
        .where(
            Appointment.patient_id == appt.patient_id,
            Appointment.id != appt.id,
            Appointment.status == AppointmentStatus.completed,
        )
        .limit(1)
    )
    signed = db.scalar(
        select(Consultation.id)
        .where(
            Consultation.patient_id == appt.patient_id,
            Consultation.status == ConsultationStatus.signed,
        )
        .limit(1)
    )
    return seen is None and signed is None


def forms_for(db: Session, appt: Appointment) -> list[tuple[PracticeForm, FormResponse | None]]:
    """The forms this visit needs, with the answers when there are any. Answers to the same
    version of a form count for a year; answers given for this visit always count."""
    forms = db.scalars(
        select(PracticeForm)
        .where(PracticeForm.practice_id == appt.practice_id, PracticeForm.active.is_(True))
        .order_by(PracticeForm.title, PracticeForm.id)
    ).all()
    new = any(f.applies_to == "new" for f in forms) and _is_new(db, appt)
    out = []
    for f in forms:
        if f.applies_to == "new" and not new:
            continue
        response = db.scalar(
            select(FormResponse)
            .where(
                FormResponse.form_id == f.id,
                FormResponse.patient_id == appt.patient_id,
                or_(
                    FormResponse.appointment_id == appt.id,
                    (FormResponse.form_version == f.version)
                    & (FormResponse.submitted_at > appt.starts_at - ANSWERS_LAST),
                ),
            )
            .order_by(FormResponse.submitted_at.desc())
            .limit(1)
        )
        out.append((f, response))
    return out


def _clean(question: dict, value) -> str:
    text = value.strip() if isinstance(value, str) else ""
    label = question["label"]
    if not text:
        if question.get("required"):
            raise HTTPException(422, f"Please answer: {label}")
        return ""
    if question["type"] == "yes_no" and text not in ("yes", "no"):
        raise HTTPException(422, f"Please choose yes or no: {label}")
    if question["type"] == "choice" and text not in question.get("options", []):
        raise HTTPException(422, f"Please choose one of the answers: {label}")
    if question["type"] == "date":
        try:
            date.fromisoformat(text)
        except ValueError:
            raise HTTPException(422, f"Please give a real date: {label}")
    limit = 200 if question["type"] == "text" else 2000
    if len(text) > limit:
        raise HTTPException(422, f"This answer is too long (at most {limit} characters): {label}")
    return text


def answer_form(
    db: Session, appt: Appointment, form_id: str, actor: str, answers: dict | None, signed_name: str
) -> None:
    """Save the answers with the questions as they were. ``answers`` is None for a form
    filled in on paper. Answering again before the visit replaces the answers."""
    form = next((f for f, _ in forms_for(db, appt) if f.id == form_id), None)
    if form is None:
        raise HTTPException(404, "This form isn't needed for this visit")
    clean = (
        {q["id"]: a for q in form.questions if (a := _clean(q, answers.get(q["id"])))}
        if answers is not None
        else {}
    )
    prep = for_visit(db, appt)
    # Wait for the same form being sent at this moment, so there is one set of answers.
    db.execute(
        update(VisitPrep)
        .where(VisitPrep.id == prep.id)
        .values(practice_id=VisitPrep.practice_id)
        .execution_options(synchronize_session=False)
    )
    response = db.scalar(
        select(FormResponse).where(FormResponse.form_id == form.id, FormResponse.appointment_id == appt.id)
    )
    signed_name = signed_name.strip()
    if response is not None and (response.form_version, response.answers, response.signed_name) == (
        form.version,
        clean,
        signed_name,
    ):
        return  # a second tap
    if response is None:
        response = FormResponse(
            practice_id=appt.practice_id, form_id=form.id, patient_id=appt.patient_id, appointment_id=appt.id
        )
        db.add(response)
    response.form_version = form.version
    response.form_snapshot = {
        "title": form.title,
        "intro": form.intro,
        "questions": form.questions,
        "on_paper": answers is None,
    }
    response.answers, response.signed_name = clean, signed_name
    response.submitted_at = datetime.now(timezone.utc)
    db.flush()
    if all(r is not None for _, r in forms_for(db, appt)):
        prep.forms_completed_at = datetime.now(timezone.utc)
    _record(db, appt, "prep_form", actor, form=form.title, version=form.version, on_paper=answers is None)


# --- details, consent and cost ---------------------------------------------------


def _record(db: Session, appt: Appointment, action: str, actor: str, **detail) -> None:
    audit.record(
        db,
        practice_id=appt.practice_id,
        actor=actor,
        action=action,
        entity="appointment",
        entity_id=appt.id,
        detail=detail,
    )


def confirm_details(db: Session, appt: Appointment, changes: dict, actor: str) -> None:
    from .routers.patients import apply_changes

    p = appt.patient
    if p.contact_channel == ContactChannel.proxy:
        # Their messages go to this person, so only the practice changes it.
        changes = {k: v for k, v in changes.items() if not k.startswith("proxy_")}
    if "proxy_mobile" in changes:
        changes["proxy_mobile"] = normalise_za_mobile(changes["proxy_mobile"])
    changed = sorted(k for k, v in changes.items() if (v or None) != (getattr(p, k) or None))
    apply_changes(p, {k: v or None for k, v in changes.items()})
    prep = for_visit(db, appt)
    if prep.details_confirmed_at is None:
        _record(db, appt, "prep_details", actor)
    prep.details_confirmed_at = datetime.now(timezone.utc)
    if changed:
        audit.record(
            db,
            practice_id=p.practice_id,
            actor=actor,
            action="update",
            entity="patient",
            entity_id=p.id,
            detail={"fields": changed},
        )


def give_consent(db: Session, appt: Appointment, signed_name: str, actor: str) -> None:
    prep, now = for_visit(db, appt), datetime.now(timezone.utc)
    if prep.consent_at is not None:
        return
    prep.consent_at = now
    appt.patient.popia_consent_at = appt.patient.popia_consent_at or now
    _record(db, appt, "prep_consent", actor, signed_name=signed_name.strip())


def _estimate(db: Session, patient: Patient, amount_cents: int):
    """What the medical aid is expected to pay, or None when that can't be worked out here."""
    try:
        claims = importlib.import_module("app.claims")
    except ImportError:
        return None
    return claims.estimate(db, patient, amount_cents)


def cost(db: Session, appt: Appointment) -> dict | None:
    """What this visit costs, as shown to the patient. None when no price is set for it.
    ``patient_cents`` is None while the medical aid's part isn't known."""
    price = visit_types.tariff_for(db, appt.practice_id, appt.consultation_type)
    if price is None:
        return None
    fee = price.amount_cents
    out = {"code": price.code, "description": price.description, "fee_cents": fee}
    guess = _estimate(db, appt.patient, fee)
    if guess is not None:
        return {
            **out,
            "aid_cents": guess.aid_cents,
            "patient_cents": guess.patient_cents,
            "basis": guess.basis,
        }
    if appt.patient.medical_aid_number:
        return {**out, "aid_cents": 0, "patient_cents": None, "basis": "not_checked"}
    return {**out, "aid_cents": 0, "patient_cents": fee, "basis": "private"}


def accept_cost(db: Session, appt: Appointment, fee_cents: int, actor: str) -> None:
    now_shown = cost(db, appt)
    if now_shown is None:
        raise HTTPException(409, "There is no set price for this visit")
    if now_shown["fee_cents"] != fee_cents:
        raise HTTPException(409, "The price has changed. Please look at the new price first.")
    prep = for_visit(db, appt)
    if cost_agreed(prep, now_shown):
        return
    prep.cost_shown, prep.cost_accepted_at = now_shown, datetime.now(timezone.utc)
    _record(db, appt, "prep_cost", actor)


def cost_agreed(prep: VisitPrep | None, now_cost: dict | None) -> bool:
    """The patient agreed to the price as it is now."""
    return bool(
        prep
        and prep.cost_accepted_at
        and now_cost
        and (prep.cost_shown or {}).get("fee_cents") == now_cost["fee_cents"]
    )
