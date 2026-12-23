"""Getting ready for a visit. The same steps are served three times, to three kinds of people:

- /portal/appointments/{id}/prep   the patient, signed in
- /prepare/{token}/prep            whoever has the link and knows the date of birth
- /appointments/{id}/prep          staff, doing it with someone who has no phone

plus the practice's forms and what patients answered.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, limits, prepare, readiness
from .. import documents as docs
from ..config import get_settings
from ..db import get_db
from ..models import (
    Appointment,
    ContactChannel,
    DocumentKind,
    FormResponse,
    Patient,
    Practice,
    PracticeForm,
    Role,
    StaffUser,
)
from ..notifications import notify_patient
from ..realtime import hub
from ..schemas import CardScanIn, CardScanOut, DocumentIn
from ..schemas_before_visit import (
    AnswerOut,
    BirthDateIn,
    CostIn,
    FormAnswersIn,
    FormIn,
    FormOut,
    FormResponseOut,
    FormUpdate,
    LinkSentOut,
    PrepareHello,
    PrepCostOut,
    PrepDetailsIn,
    PrepDetailsOut,
    PrepFormOut,
    PrepOut,
    PrepSessionOut,
    SignIn,
)
from ..security import CLINICAL, FRONT_DESK, require_roles
from ..services import local_when
from .appointments import _appt
from .patients import get_patient
from .portal import _my_appointment, current_patient

router = APIRouter(tags=["getting ready"])
DB = Annotated[Session, Depends(get_db)]
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
Clinician = Annotated[StaffUser, Depends(require_roles(*CLINICAL))]
Manager = Annotated[StaffUser, Depends(require_roles(Role.practice_manager))]
Me = Annotated[Patient, Depends(current_patient)]
_bearer = HTTPBearer(auto_error=False)
SESSION = timedelta(hours=2)


@dataclass
class Visit:
    """The visit being prepared, and who is doing it."""

    appt: Appointment
    actor: str
    name: str


# --- who may open the steps ------------------------------------------------------


def _signed_in(appointment_id: str, patient: Me, db: DB) -> Visit:
    appt = _my_appointment(db, patient, appointment_id)
    return Visit(appt, f"patient:{patient.id}", f"{patient.first_name} {patient.last_name}")


def _with_staff(appointment_id: str, user: Staff, db: DB) -> Visit:
    return Visit(_appt(db, user.practice_id, appointment_id), user.id, user.full_name)


def _session(prep, appt: Appointment) -> str:
    # The link's own hash is in it, so a new link ends sessions of the old one.
    payload = {
        "scope": "prepare",
        "sub": appt.id,
        "link": prep.token_hash[:20],
        "exp": datetime.now(timezone.utc) + SESSION,
    }
    return jwt.encode(payload, get_settings().jwt_secret, algorithm="HS256")


def _by_link(
    token: str, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)], db: DB
) -> Visit:
    prep, appt = prepare.by_token(db, token)
    again = HTTPException(401, "Please give the date of birth again")
    try:
        payload = jwt.decode(
            creds.credentials if creds else "", get_settings().jwt_secret, algorithms=["HS256"]
        )
    except jwt.PyJWTError:
        raise again
    if (
        payload.get("scope") != "prepare"
        or payload.get("sub") != appt.id
        or payload.get("link") != prep.token_hash[:20]
        or (prep.attempts or 0) >= prepare.MAX_TRIES
    ):
        raise again
    return Visit(appt, f"patient:{appt.patient_id}", f"{appt.patient.first_name} {appt.patient.last_name}")


# --- the steps -------------------------------------------------------------------


def _view(db: Session, appt: Appointment) -> PrepOut:
    p, practice = appt.patient, db.get(Practice, appt.practice_id)
    prep = prepare.for_visit(db, appt)
    price = prepare.cost(db, appt)
    agreed = prepare.cost_agreed(prep, price)
    forms = [
        PrepFormOut(id=f.id, title=f.title, intro=f.intro, questions=f.questions, done=r is not None)
        for f, r in prepare.forms_for(db, appt)
    ]
    consent_at = prep.consent_at or p.popia_consent_at
    return PrepOut(
        appointment_id=appt.id,
        starts_at=appt.starts_at,
        doctor_name=appt.practitioner_name,
        visit_type=appt.consultation_type,
        reference=appt.reference,
        practice_name=practice.name,
        practice_phone=practice.phone,
        patient_name=appt.patient_name,
        for_child=p.guardian_patient_id is not None,
        details=PrepDetailsOut.model_validate(p),
        can_change_contact_person=p.contact_channel != ContactChannel.proxy,
        details_confirmed_at=prep.details_confirmed_at,
        forms=forms,
        consent_at=consent_at,
        cost=PrepCostOut(**price) if price else None,
        cost_accepted_at=prep.cost_accepted_at if agreed else None,
        all_done=bool(
            prep.details_confirmed_at and consent_at and all(f.done for f in forms) and (agreed or not price)
        ),
    )


def _done(db: Session, visit: Visit) -> PrepOut:
    appt = visit.appt
    readiness.refresh(db, appt, visit.actor)
    db.commit()
    hub.notify(appt.practice_id, {"type": "appointment.changed", "id": appt.id})
    out = _view(db, appt)
    db.commit()
    return out


def _add_steps(base: str, who: Callable, *, on_paper: bool = False) -> None:
    def ongoing(visit: Annotated[Visit, Depends(who)]) -> Visit:
        if prepare.is_over(visit.appt):
            raise HTTPException(410, prepare.OVER)
        return visit

    Now = Annotated[Visit, Depends(ongoing)]

    @router.get(base, response_model=PrepOut)
    def steps(visit: Now, db: DB):
        out = _view(db, visit.appt)
        db.commit()
        return out

    @router.post(f"{base}/details", response_model=PrepOut)
    def details(body: PrepDetailsIn, visit: Now, db: DB):
        prepare.confirm_details(db, visit.appt, body.model_dump(exclude_unset=True), visit.actor)
        return _done(db, visit)

    @router.post(f"{base}/medical-aid-card", response_model=CardScanOut, status_code=201)
    def card(body: CardScanIn, visit: Now, db: DB):
        """Keep the photo and read the details off it. Nothing changes until they are confirmed."""
        doc = docs.build(
            DocumentIn(kind=DocumentKind.medical_aid_card, data_base64=body.data_base64, title=body.side),
            practice_id=visit.appt.practice_id,
            patient_id=visit.appt.patient_id,
            actor=visit.actor,
            actor_name=visit.name,
        )
        db.add(doc)
        db.flush()
        audit.record(
            db,
            practice_id=visit.appt.practice_id,
            actor=visit.actor,
            action="create",
            entity="document",
            entity_id=doc.id,
            detail={"kind": doc.kind.value},
        )
        db.commit()
        read, message = docs.read_card_details(doc)
        return CardScanOut(document=docs.to_out(doc), details=read, message=message)

    if on_paper:

        @router.post(f"{base}/forms/{{form_id}}/paper", response_model=PrepOut)
        def paper_form(form_id: str, visit: Now, db: DB):
            """The patient filled it in on paper. The front desk doesn't type health answers."""
            prepare.answer_form(db, visit.appt, form_id, visit.actor, None, visit.name)
            return _done(db, visit)

    else:

        @router.post(f"{base}/forms/{{form_id}}", response_model=PrepOut)
        def form(form_id: str, body: FormAnswersIn, visit: Now, db: DB):
            prepare.answer_form(db, visit.appt, form_id, visit.actor, body.answers, body.signed_name)
            return _done(db, visit)

    @router.post(f"{base}/consent", response_model=PrepOut)
    def consent(body: SignIn, visit: Now, db: DB):
        prepare.give_consent(db, visit.appt, body.signed_name, visit.actor)
        return _done(db, visit)

    @router.post(f"{base}/cost", response_model=PrepOut)
    def cost(body: CostIn, visit: Now, db: DB):
        prepare.accept_cost(db, visit.appt, body.fee_cents, visit.actor)
        return _done(db, visit)


_add_steps("/portal/appointments/{appointment_id}/prep", _signed_in)
_add_steps("/prepare/{token}/prep", _by_link)
_add_steps("/appointments/{appointment_id}/prep", _with_staff, on_paper=True)


# --- the link --------------------------------------------------------------------


@router.get("/prepare/{token}", response_model=PrepareHello)
def hello(token: str, db: DB):
    _, appt = prepare.by_token(db, token)
    practice = db.get(Practice, appt.practice_id)
    return PrepareHello(practice_name=practice.name, practice_phone=practice.phone)


@router.post("/prepare/{token}/open", response_model=PrepSessionOut)
def open_link(token: str, body: BirthDateIn, request: Request, db: DB):
    tries = limits.open_link(db, request)
    prep, appt = prepare.by_token(db, token)
    prepare.check_birth_date(db, prep, appt, body.date_of_birth)
    tries.give_back(db)
    return PrepSessionOut(access_token=_session(prep, appt))


@router.post("/appointments/{appointment_id}/prep-link", response_model=LinkSentOut)
def send_link(appointment_id: str, user: Staff, db: DB):
    """Send the patient a new link. The one they had stops working."""
    appt = _appt(db, user.practice_id, appointment_id)
    if prepare.is_over(appt):
        raise HTTPException(409, "This visit is over or cancelled, so there is nothing to get ready")
    if not prepare.can_get_link(db, appt.patient):
        raise HTTPException(409, "This patient has no phone or email. Do the steps with them instead.")
    if not prepare.claim_link(db, appt):
        raise HTTPException(409, "A link was just sent. Please wait a minute before sending another.")
    url = prepare.new_link(db, appt)
    notify_patient(
        db,
        appt.patient,
        "Get ready for your visit",
        f"Please get ready for your visit on {local_when(appt.starts_at)}. It takes a few minutes: {url}",
        {"type": "prepare", "appointment_id": appt.id},
    )
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="prep_link",
        entity="appointment",
        entity_id=appt.id,
    )
    db.commit()
    hub.notify(user.practice_id, {"type": "appointment.changed", "id": appt.id})
    return LinkSentOut(url=url)


# --- the practice's forms ----------------------------------------------------------


def _with_ids(questions: list[dict]) -> list[dict]:
    seen: set[str] = set()
    for q in questions:
        if not q["id"] or q["id"] in seen:
            q["id"] = uuid.uuid4().hex[:12]
        seen.add(q["id"])
    return questions


@router.get("/practice-forms", response_model=list[FormOut])
def practice_forms(user: Staff, db: DB):
    return list(
        db.scalars(
            select(PracticeForm)
            .where(PracticeForm.practice_id == user.practice_id)
            .order_by(PracticeForm.title, PracticeForm.id)
        )
    )


@router.post("/practice-forms", response_model=FormOut, status_code=201)
def add_form(body: FormIn, user: Manager, db: DB):
    data = body.model_dump()
    data["questions"] = _with_ids(data["questions"])
    form = PracticeForm(practice_id=user.practice_id, **data)
    db.add(form)
    db.flush()
    audit.record(
        db, practice_id=user.practice_id, actor=user.id, action="create", entity="form", entity_id=form.id
    )
    db.commit()
    return form


@router.patch("/practice-forms/{form_id}", response_model=FormOut)
def change_form(form_id: str, body: FormUpdate, user: Manager, db: DB):
    """Changing what patients read makes a new version. Earlier answers keep the questions they had."""
    form = db.get(PracticeForm, form_id)
    if form is None or form.practice_id != user.practice_id:
        raise HTTPException(404, "Form not found")
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if "questions" in changes:
        changes["questions"] = _with_ids(changes["questions"])
    if any(k in changes and changes[k] != getattr(form, k) for k in ("title", "intro", "questions")):
        form.version += 1
    for k, v in changes.items():
        setattr(form, k, v)
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="update",
        entity="form",
        entity_id=form.id,
        detail={"version": form.version},
    )
    db.commit()
    return form


@router.get("/patients/{patient_id}/form-responses", response_model=list[FormResponseOut])
def form_responses(patient_id: str, user: Clinician, db: DB):
    """What the patient answered, newest first. Answers are about health, so only clinicians read them."""
    get_patient(db, user.practice_id, patient_id)
    rows = db.scalars(
        select(FormResponse)
        .where(FormResponse.practice_id == user.practice_id, FormResponse.patient_id == patient_id)
        .order_by(FormResponse.submitted_at.desc())
    ).all()
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="view",
        entity="form_responses",
        entity_id=patient_id,
    )
    db.commit()
    out = []
    for r in rows:
        seen = r.form_snapshot or {}
        out.append(
            FormResponseOut(
                id=r.id,
                title=seen.get("title", "Form"),
                version=r.form_version,
                answers=[
                    AnswerOut(
                        question=q["label"],
                        answer=r.answers[q["id"]].capitalize()
                        if q["type"] == "yes_no"
                        else r.answers[q["id"]],
                    )
                    for q in seen.get("questions", [])
                    if r.answers.get(q["id"])
                ],
                signed_name=r.signed_name,
                on_paper=bool(seen.get("on_paper")),
                submitted_at=r.submitted_at,
            )
        )
    return out
