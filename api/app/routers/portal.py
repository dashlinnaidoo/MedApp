"""Patient-facing API, used by both the mobile app and the patient website.

Patients sign in with a one-time code sent by SMS, so they need no password,
and the same flow works on a basic phone with a browser at the practice
kiosk or on a family member's device.
"""

import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Annotated

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, booking, limits, visit_flow, visit_types, waitlist
from .. import documents as docs
from .. import results_catalogue as cat
from ..billing import receipt, to_out
from ..claim_schemas import ReceiptOut
from ..config import get_settings
from ..db import get_db
from ..models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Consultation,
    ConsultationStatus,
    DocumentKind,
    Invoice,
    InvoiceStatus,
    OutboundMessage,
    Patient,
    PatientDevice,
    PatientDocument,
    PatientLoginCode,
    PatientResult,
    Payment,
    Practice,
    Role,
    StaffUser,
)
from ..notifications import NEW_MESSAGE, SIGN_IN_CODE, forget_devices, send_push, send_sms
from ..phone import normalise_za_mobile
from ..realtime import hub
from ..scheduling import is_open, open_slots, slot_length, why_no_times
from ..schemas import (
    AppointmentOut,
    CardScanIn,
    CardScanOut,
    ClosedOut,
    CodeRequestOut,
    DeviceIn,
    DocumentOut,
    OtpRequestIn,
    OtpVerifyIn,
    PatientBookingIn,
    PatientIn,
    PatientOut,
    PatientUpdate,
    PortalDocumentIn,
    PortalMessageOut,
    PortalResultOut,
    PortalVisitOut,
    PracticeNameOut,
    PractitionerOut,
    SelfCheckInOut,
    StatementOut,
    TokenOut,
)
from ..schemas_before_visit import MoveIn
from ..services import (
    day_bounds,
    ensure_number_free,
    estimate_wait,
    place_in_line,
    reserve_calendar,
    waiting_queue,
)
from ..tasks import close_for_visit
from .appointments import create_appointment
from .documents import file_response
from .patients import apply_changes

router = APIRouter(prefix="/portal", tags=["patient portal"])
DB = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)
MAX_ATTEMPTS = 5


def generate_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def _patient_token(p: Patient) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": p.id, "practice_id": p.practice_id, "scope": "patient",
               "iat": now, "exp": now + timedelta(days=7)}
    return jwt.encode(payload, get_settings().jwt_secret, algorithm="HS256")


def current_patient(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)], db: DB
) -> Patient:
    err = HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in")
    if creds is None:
        raise err
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise err
    if payload.get("scope") != "patient":
        raise err
    p = db.get(Patient, payload["sub"])
    if p is None:
        raise err
    return p


Me = Annotated[Patient, Depends(current_patient)]


@router.post("/register", response_model=PatientOut, status_code=201)
def self_register(practice_id: str, body: PatientIn, request: Request, db: DB):
    """Self-registration from the practice's link or QR code."""
    limits.register(db, request)
    if db.get(Practice, practice_id) is None:
        raise HTTPException(404, "Practice not found")
    if not body.popia_consent:
        raise HTTPException(422, "Consent to process your information is required")
    data = body.model_dump(exclude={"popia_consent", "guardian_patient_id"})
    data["mobile_number"] = normalise_za_mobile(body.mobile_number)
    data["proxy_mobile"] = normalise_za_mobile(body.proxy_mobile)
    ensure_number_free(db, practice_id, data["mobile_number"],
                       "We can't register that number here. Please sign in, or ask reception to help.")
    p = Patient(**data, practice_id=practice_id, popia_consent_at=datetime.now(timezone.utc))
    db.add(p)
    db.flush()
    audit.record(db, practice_id=practice_id, actor=f"patient:{p.id}", action="self_register",
                 entity="patient", entity_id=p.id)
    db.commit()
    return p


@router.post("/login/request-code", status_code=202, response_model=CodeRequestOut)
def request_code(body: OtpRequestIn, request: Request, db: DB):
    mobile = normalise_za_mobile(body.mobile_number)
    limits.ask_for_code(db, "sign-in", mobile or "", request)
    p = db.scalar(select(Patient).where(Patient.practice_id == body.practice_id,
                                        Patient.mobile_number == mobile,
                                        Patient.guardian_patient_id.is_(None)))
    out = CodeRequestOut(detail="If that number is registered, we've sent a code.")
    # Same answer whether or not the number exists, so the endpoint
    # can't be used to find out who is a patient.
    if p is not None:
        code = generate_code()
        db.add(PatientLoginCode(
            patient_id=p.id,
            code_hash=bcrypt.hashpw(code.encode(), bcrypt.gensalt()).decode(),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        ))
        db.commit()  # saved before anything is sent, so a slow push server holds no lock
        text = f"Your MediFlow sign-in code is {code}. It expires in 10 minutes."
        # Phones the patient signed in on before get a push notification;
        # otherwise (or if push fails) the code goes by SMS.
        tokens = list(db.scalars(select(PatientDevice.push_token)
                                 .where(PatientDevice.patient_id == p.id)))
        sent = send_push(tokens, "MediFlow sign-in code", text, {"type": "login_code", "code": code})
        if sent.gone:
            forget_devices(db, sent.gone)
        if not sent:
            send_sms(db, p, mobile, text)
        db.commit()
        if get_settings().shows_codes:
            out.dev_code = code
    return out


@router.post("/login/verify", response_model=TokenOut)
def verify_code(body: OtpVerifyIn, request: Request, db: DB):
    mobile = normalise_za_mobile(body.mobile_number)
    attempt = limits.CodeTry(db, "sign-in", mobile or "", request)
    err = HTTPException(status.HTTP_401_UNAUTHORIZED, "Code is wrong or has expired")
    p = db.scalar(select(Patient).where(Patient.practice_id == body.practice_id,
                                        Patient.mobile_number == mobile,
                                        Patient.guardian_patient_id.is_(None)))
    if p is None:
        raise err
    rec = db.scalars(
        select(PatientLoginCode)
        .where(PatientLoginCode.patient_id == p.id, PatientLoginCode.used.is_(False))
        .order_by(PatientLoginCode.id.desc())
    ).first()
    if rec is None or rec.attempts >= MAX_ATTEMPTS:
        raise err
    expires = rec.expires_at if rec.expires_at.tzinfo else rec.expires_at.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        raise err
    rec.attempts += 1
    if not bcrypt.checkpw(body.code.encode(), rec.code_hash.encode()):
        db.commit()
        raise err
    rec.used = True
    db.commit()
    attempt.succeeded()
    return TokenOut(access_token=_patient_token(p))


@router.get("/me", response_model=PatientOut)
def me(patient: Me):
    return patient


@router.get("/me/family", response_model=list[PatientOut])
def family(patient: Me, db: DB):
    return list(db.scalars(select(Patient).where(Patient.guardian_patient_id == patient.id)))


def _allowed_patient_ids(db: Session, patient: Patient) -> set[str]:
    ids = {patient.id}
    ids.update(db.scalars(select(Patient.id).where(Patient.guardian_patient_id == patient.id)))
    return ids


@router.get("/appointments", response_model=list[AppointmentOut])
def my_appointments(patient: Me, db: DB):
    ids = _allowed_patient_ids(db, patient)
    stmt = select(Appointment).where(Appointment.patient_id.in_(ids)).order_by(Appointment.starts_at)
    return list(db.scalars(stmt))


@router.post("/appointments", response_model=AppointmentOut, status_code=201)
def book(body: PatientBookingIn, patient: Me, db: DB, source: BookingSource = BookingSource.patient_app):
    if source not in (BookingSource.patient_app, BookingSource.patient_web):
        raise HTTPException(422, "Invalid source")
    target_id = body.for_patient_id or patient.id
    if target_id not in _allowed_patient_ids(db, patient):
        raise HTTPException(403, "You can only book for yourself or your dependants")
    if not body.practitioner_id:
        raise HTTPException(422, "Choose a doctor")
    kind = visit_types.find(db, patient.practice_id, body.consultation_type)
    if kind is not None and not kind.online:
        raise HTTPException(409, "Please phone the practice to book this kind of visit.")
    reserve_calendar(db, body.practitioner_id)
    if not is_open(db, patient.practice_id, body.practitioner_id, body.starts_at,
                   kind.minutes if kind else None):
        raise HTTPException(409, "That time is no longer available. Please pick another.")
    target = db.get(Patient, target_id)
    appt = create_appointment(db, patient.practice_id, target, starts_at=body.starts_at,
                              duration_minutes=kind.minutes if kind else slot_length(
                                  db, patient.practice_id, body.practitioner_id, body.starts_at),
                              consultation_type=body.consultation_type,
                              practitioner_id=body.practitioner_id, source=source)
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}",
                 action="create", entity="appointment", entity_id=appt.id)
    db.commit()
    hub.notify(appt.practice_id, {"type": "appointment.created", "id": appt.id})
    return appt


def _my_appointment(db: Session, patient: Patient, appointment_id: str) -> Appointment:
    appt = db.get(Appointment, appointment_id)
    if appt is None or appt.patient_id not in _allowed_patient_ids(db, patient):
        raise HTTPException(404, "Appointment not found")
    return appt


@router.post("/appointments/{appointment_id}/confirm", response_model=AppointmentOut)
def confirm(appointment_id: str, patient: Me, db: DB):
    """The patient says they are coming."""
    appt = _my_appointment(db, patient, appointment_id)
    if booking.confirm(db, appt, f"patient:{patient.id}"):
        db.commit()
        hub.notify(appt.practice_id, {"type": "appointment.changed", "id": appt.id})
    return appt


@router.post("/appointments/{appointment_id}/move", response_model=AppointmentOut)
def move(appointment_id: str, body: MoveIn, patient: Me, db: DB):
    """Change a booking to another open time. The old time is only given up once the new one is theirs."""
    appt = _my_appointment(db, patient, appointment_id)
    booking.move(db, appt, body.starts_at, body.practitioner_id, f"patient:{patient.id}")
    db.commit()
    hub.notify(appt.practice_id, {"type": "appointment.changed", "id": appt.id})
    return appt


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel(appointment_id: str, patient: Me, db: DB):
    appt = db.get(Appointment, appointment_id)
    if appt is None or appt.patient_id not in _allowed_patient_ids(db, patient):
        raise HTTPException(404, "Appointment not found")
    if appt.status not in (AppointmentStatus.booked, AppointmentStatus.confirmed):
        raise HTTPException(409, "This appointment can no longer be cancelled online")
    appt.status = AppointmentStatus.cancelled
    close_for_visit(db, appt, "The patient cancelled the booking", f"patient:{patient.id}")
    if appt.practitioner_id:
        waitlist.offer_slot(db, appt.practitioner_id, appt.starts_at, appt.duration_minutes)
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}",
                 action="cancel", entity="appointment", entity_id=appt.id)
    db.commit()
    hub.notify(appt.practice_id, {"type": "appointment.changed", "id": appt.id})
    return appt


@router.post("/appointments/{appointment_id}/check-in", response_model=SelfCheckInOut)
def self_check_in(appointment_id: str, patient: Me, db: DB):
    """Check in on your own phone when you arrive, instead of queueing at reception."""
    appt = db.get(Appointment, appointment_id)
    if appt is None or appt.patient_id not in _allowed_patient_ids(db, patient):
        raise HTTPException(404, "Appointment not found")
    start, end = day_bounds(datetime.now(timezone.utc))
    starts = appt.starts_at if appt.starts_at.tzinfo else appt.starts_at.replace(tzinfo=timezone.utc)
    if not (start <= starts <= end):
        raise HTTPException(409, "You can check in on the day of your appointment")
    if appt.status not in (AppointmentStatus.booked, AppointmentStatus.confirmed,
                           AppointmentStatus.checked_in):
        raise HTTPException(409, "This appointment can't be checked in")
    if visit_flow.check_in(db, appt):
        audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}",
                     action="check_in", entity="appointment", entity_id=appt.id)
        db.commit()
        hub.notify(appt.practice_id, {"type": "queue.changed", "id": appt.id, "status": "checked_in"})
    q = waiting_queue(db, appt.practice_id)
    return SelfCheckInOut(appointment=appt, queue_position=place_in_line(db, q, appt),
                          estimated_wait_minutes=estimate_wait(db, q, appt))


@router.get("/practice", response_model=PracticeNameOut)
def my_practice(patient: Me, db: DB):
    return db.get(Practice, patient.practice_id)


@router.get("/visits", response_model=list[PortalVisitOut])
def my_visits(patient: Me, db: DB):
    """Signed visit summaries for the patient and their dependants, newest first.
    The doctor's own clinical notes stay in the practice."""
    ids = _allowed_patient_ids(db, patient)
    names = {p.id: f"{p.first_name} {p.last_name}"
             for p in db.scalars(select(Patient).where(Patient.id.in_(ids)))}
    rows = db.scalars(select(Consultation).where(
        Consultation.patient_id.in_(ids), Consultation.status == ConsultationStatus.signed,
    ).order_by(Consultation.signed_at.desc())).all()
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}", action="view",
                 entity="visit_summaries", entity_id=patient.id)
    db.commit()
    return [PortalVisitOut(
        id=c.id, patient_id=c.patient_id, patient_name=names.get(c.patient_id, ""),
        doctor_name=c.practitioner_name, seen_on=c.signed_at or c.created_at,
        summary=c.patient_summary or "", diagnoses=[d.get("description") or d["code"] for d in c.diagnoses],
        prescriptions=c.prescriptions, sick_note_days=c.sick_note_days, follow_up=c.follow_up,
    ) for c in rows]


@router.patch("/me", response_model=PatientOut)
def update_me(body: PatientUpdate, patient: Me, db: DB):
    """Patients keep their own contact and medical aid details up to date."""
    changes = body.model_dump(exclude_unset=True, exclude={"allergies", "chronic_conditions"})
    for k in ("mobile_number", "proxy_mobile"):
        if k in changes:
            changes[k] = normalise_za_mobile(changes[k])
    mobile = changes.get("mobile_number", patient.mobile_number)
    if mobile != patient.mobile_number:
        # The number is how patients sign in, so it can't be emptied or shared.
        if not mobile:
            raise HTTPException(422, "Please keep a cellphone number: it's how you sign in")
        ensure_number_free(db, patient.practice_id, mobile, ignore_id=patient.id,
                           message="We can't change to that number here. Please ask reception to help.")
    apply_changes(patient, changes)
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}",
                 action="update", entity="patient", entity_id=patient.id,
                 detail={"fields": sorted(changes)})
    db.commit()
    return patient


@router.get("/practitioners", response_model=list[PractitionerOut])
def practitioners(patient: Me, db: DB):
    rows = db.scalars(select(StaffUser).where(
        StaffUser.practice_id == patient.practice_id, StaffUser.role == Role.doctor,
        StaffUser.is_active.is_(True)))
    return [PractitionerOut(id=u.id, full_name=u.full_name) for u in rows]


@router.get("/availability")
def availability(practitioner_id: str, day: date, patient: Me, db: DB,
                 visit_type: str | None = None, moving: str | None = None) -> list[str]:
    """``moving`` is a booking the patient wants to move: times that fit it, counting its own as free."""
    doc = db.get(StaffUser, practitioner_id)
    if doc is None or doc.practice_id != patient.practice_id:
        raise HTTPException(404, "Doctor not found")
    minutes = (_my_appointment(db, patient, moving).duration_minutes if moving
               else visit_types.minutes_for(db, patient.practice_id, visit_type))
    return [s.isoformat() for s in open_slots(db, patient.practice_id, practitioner_id, day, minutes,
                                              ignore_id=moving)]


@router.get("/availability/closed", response_model=ClosedOut)
def availability_closed(practitioner_id: str, day: date, patient: Me, db: DB):
    """Why a day has no times, e.g. a public holiday or the doctor is away."""
    doc = db.get(StaffUser, practitioner_id)
    if doc is None or doc.practice_id != patient.practice_id:
        raise HTTPException(404, "Doctor not found")
    return ClosedOut(reason=why_no_times(db, patient.practice_id, practitioner_id, day))


@router.get("/statement", response_model=StatementOut)
def statement(patient: Me, db: DB):
    """Approved invoices for the patient and their dependants."""
    rows = db.scalars(select(Invoice).where(
        Invoice.account_holder_id == patient.id,
        Invoice.status == InvoiceStatus.approved).order_by(Invoice.created_at.desc())).all()
    out = [to_out(db, i) for i in rows]
    awaiting = sum(i.awaiting_medical_aid_cents for i in out)
    to_send = sum(i.to_send_medical_aid_cents for i in out)
    for i in out:
        i.claim_note = None  # for staff: it can say why a scheme refused
    return StatementOut(invoices=out, balance_cents=sum(i.balance_cents for i in out) - awaiting - to_send,
                        awaiting_medical_aid_cents=awaiting, to_send_medical_aid_cents=to_send)


@router.get("/payments/{payment_id}/receipt", response_model=ReceiptOut)
def my_receipt(payment_id: str, patient: Me, db: DB):
    x = db.get(Payment, payment_id)
    if x is None or x.invoice.account_holder_id != patient.id:
        raise HTTPException(404, "Payment not found")
    return receipt(db, x)


@router.post("/devices", status_code=204)
def register_device(body: DeviceIn, patient: Me, db: DB):
    """Remember this phone so future sign-in codes and reminders arrive as push notifications."""
    dev = db.scalar(select(PatientDevice).where(PatientDevice.push_token == body.push_token))
    if dev is None:
        db.add(PatientDevice(patient_id=patient.id, push_token=body.push_token, platform=body.platform))
    else:
        dev.patient_id, dev.platform = patient.id, body.platform
    db.commit()


@router.post("/devices/remove", status_code=204)
def remove_device(body: DeviceIn, patient: Me, db: DB):
    """Called on sign-out so a shared phone stops getting this patient's codes."""
    dev = db.scalar(select(PatientDevice).where(PatientDevice.push_token == body.push_token,
                                                PatientDevice.patient_id == patient.id))
    if dev:
        db.delete(dev)
        db.commit()


@router.get("/notifications", response_model=list[PortalMessageOut])
def my_messages(patient: Me, db: DB):
    """What the practice sent this family, newest first, whether or not the
    notification reached the phone. One-time codes are never listed, and a new
    message shows in its own conversation instead."""
    ids = _allowed_patient_ids(db, patient)
    names = {p.id: f"{p.first_name} {p.last_name}"
             for p in db.scalars(select(Patient).where(Patient.id.in_(ids)))}
    rows = db.scalars(select(OutboundMessage).where(
        OutboundMessage.practice_id == patient.practice_id, OutboundMessage.patient_id.in_(ids),
        OutboundMessage.title.is_not(None), OutboundMessage.title.not_in((SIGN_IN_CODE, NEW_MESSAGE)),
    ).order_by(OutboundMessage.created_at.desc(), OutboundMessage.id).limit(50))
    return [PortalMessageOut(id=m.id, patient_id=m.patient_id, patient_name=names.get(m.patient_id, ""),
                             title=m.title, body=m.body, data=m.data or {}, created_at=m.created_at)
            for m in rows]


# --- scanned documents ----------------------------------------------------
# Patients see every document in their own file and their dependants' files,
# so they can share a sick note with an employer or show a script at a pharmacy.


@router.get("/documents", response_model=list[DocumentOut])
def my_documents(patient: Me, db: DB):
    return [docs.to_out(d) for d in docs.active_for(db, _allowed_patient_ids(db, patient))
            if d.kind not in docs.RESULT_KINDS]


@router.post("/documents", response_model=DocumentOut, status_code=201)
def scan_my_document(body: PortalDocumentIn, patient: Me, db: DB):
    """Patients photograph their medical aid card, a script or a sick note from another doctor."""
    target_id = body.for_patient_id or patient.id
    if target_id not in _allowed_patient_ids(db, patient):
        raise HTTPException(403, "You can only add documents for yourself or your dependants")
    if body.kind in docs.RESULT_KINDS:
        raise HTTPException(422, "Please choose medical aid card, prescription or sick note")
    doc = docs.build(body, practice_id=patient.practice_id, patient_id=target_id,
                     actor=f"patient:{patient.id}",
                     actor_name=f"{patient.first_name} {patient.last_name} (patient)")
    db.add(doc)
    db.flush()
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}", action="create",
                 entity="document", entity_id=doc.id, detail={"kind": doc.kind.value})
    db.commit()
    return docs.to_out(doc)


@router.post("/medical-aid-card", response_model=CardScanOut, status_code=201)
def scan_my_medical_aid_card(body: CardScanIn, patient: Me, db: DB):
    """From "Update my details": save a photo of the card and read the details off it
    to fill in the form. Nothing changes on the patient until they press Save."""
    doc = scan_my_document(PortalDocumentIn(kind=DocumentKind.medical_aid_card, data_base64=body.data_base64,
                                            title=body.side, for_patient_id=body.for_patient_id), patient, db)
    details, message = docs.read_card_details(db.get(PatientDocument, doc.id))
    return CardScanOut(document=doc, details=details, message=message)


@router.get("/documents/{document_id}/file")
def open_my_document(document_id: str, patient: Me, db: DB):
    doc = db.get(PatientDocument, document_id)
    if (doc is None or doc.removed_at is not None or doc.kind in docs.RESULT_KINDS
            or doc.patient_id not in _allowed_patient_ids(db, patient)):
        raise HTTPException(404, "Document not found")
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}", action="view",
                 entity="document", entity_id=doc.id)
    db.commit()
    return file_response(doc, db.get(Patient, doc.patient_id))


@router.post("/documents/{document_id}/remove", status_code=204)
def remove_my_document(document_id: str, patient: Me, db: DB):
    """Patients can take back a photo they added themselves, e.g. a blurry one."""
    doc = db.get(PatientDocument, document_id)
    if doc is None or doc.removed_at is not None or doc.patient_id not in _allowed_patient_ids(db, patient):
        raise HTTPException(404, "Document not found")
    if doc.uploaded_by != f"patient:{patient.id}":
        raise HTTPException(403, "Only the practice can remove documents it scanned")
    docs.mark_removed(doc, f"patient:{patient.id}", "Removed by patient")
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}", action="remove",
                 entity="document", entity_id=doc.id)
    db.commit()


# --- blood and radiology results -------------------------------------------
# Only results a doctor has released, with the doctor's plain-language message.
# The staff-only clinical comment is never sent to the patient.


def _released(db: Session, patient: Patient, result_id: str) -> PatientResult:
    r = db.get(PatientResult, result_id)
    if (r is None or r.removed_at is not None or r.released_at is None
            or r.patient_id not in _allowed_patient_ids(db, patient)):
        raise HTTPException(404, "Result not found")
    return r


@router.get("/results", response_model=list[PortalResultOut])
def my_results(patient: Me, db: DB):
    ids = _allowed_patient_ids(db, patient)
    names = {p.id: f"{p.first_name} {p.last_name}"
             for p in db.scalars(select(Patient).where(Patient.id.in_(ids)))}
    stmt = (select(PatientResult)
            .where(PatientResult.patient_id.in_(ids), PatientResult.removed_at.is_(None),
                   PatientResult.released_at.is_not(None))
            .order_by(PatientResult.taken_on.desc()))
    out = []
    for r in db.scalars(stmt):
        out.append(PortalResultOut(
            id=r.id, patient_id=r.patient_id, patient_name=names.get(r.patient_id, ""),
            kind=r.kind, title=r.title, taken_on=r.taken_on, provider=r.provider,
            values=[{k: v[k] for k in ("name", "value", "unit", "low", "high", "flag")} for v in r.values],
            impression=r.impression, report=r.report, has_file=r.document_id is not None,
            released_at=r.released_at, patient_flag=r.patient_flag or "normal",
            patient_flag_label=cat.PATIENT_FLAGS.get(r.patient_flag or "normal", ""),
            patient_note=r.patient_note,
        ))
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}", action="view",
                 entity="results", entity_id=patient.id)
    db.commit()
    return out


@router.get("/results/{result_id}/file")
def open_my_result_file(result_id: str, patient: Me, db: DB):
    r = _released(db, patient, result_id)
    doc = db.get(PatientDocument, r.document_id) if r.document_id else None
    if doc is None or doc.removed_at is not None:
        raise HTTPException(404, "There is no report file for this result")
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}", action="view",
                 entity="result", entity_id=r.id)
    db.commit()
    return file_response(doc, db.get(Patient, r.patient_id))
