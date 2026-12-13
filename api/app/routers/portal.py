"""Patient-facing API, used by both the mobile app and the patient website.

Patients sign in with a one-time code sent by SMS, so they need no password,
and the same flow works on a basic phone with a browser at the practice
kiosk or on a family member's device.
"""

import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..config import get_settings
from ..db import get_db
from ..models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Patient,
    PatientLoginCode,
    Practice,
)
from ..notifications import send_sms
from ..phone import normalise_za_mobile
from ..schemas import (
    AppointmentOut,
    OtpRequestIn,
    OtpVerifyIn,
    PatientBookingIn,
    PatientIn,
    PatientOut,
    TokenOut,
)
from .appointments import create_appointment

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
def self_register(practice_id: str, body: PatientIn, db: DB):
    """Self-registration from the practice's link or QR code."""
    if db.get(Practice, practice_id) is None:
        raise HTTPException(404, "Practice not found")
    if not body.popia_consent:
        raise HTTPException(422, "Consent to process your information is required")
    data = body.model_dump(exclude={"popia_consent", "guardian_patient_id"})
    data["mobile_number"] = normalise_za_mobile(body.mobile_number)
    data["proxy_mobile"] = normalise_za_mobile(body.proxy_mobile)
    p = Patient(**data, practice_id=practice_id, popia_consent_at=datetime.now(timezone.utc))
    db.add(p)
    db.flush()
    audit.record(db, practice_id=practice_id, actor=f"patient:{p.id}", action="self_register",
                 entity="patient", entity_id=p.id)
    db.commit()
    return p


@router.post("/login/request-code", status_code=202)
def request_code(body: OtpRequestIn, db: DB):
    mobile = normalise_za_mobile(body.mobile_number)
    p = db.scalar(select(Patient).where(Patient.practice_id == body.practice_id,
                                        Patient.mobile_number == mobile,
                                        Patient.guardian_patient_id.is_(None)))
    # Same answer whether or not the number exists, so the endpoint
    # can't be used to find out who is a patient.
    if p is not None:
        code = generate_code()
        db.add(PatientLoginCode(
            patient_id=p.id,
            code_hash=bcrypt.hashpw(code.encode(), bcrypt.gensalt()).decode(),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        ))
        # Sent by SMS directly, whatever the patient's usual channel.
        send_sms(db, p, mobile, f"Your MediFlow sign-in code is {code}. It expires in 10 minutes.")
        db.commit()
    return {"detail": "If that number is registered, a code has been sent."}


@router.post("/login/verify", response_model=TokenOut)
def verify_code(body: OtpVerifyIn, db: DB):
    mobile = normalise_za_mobile(body.mobile_number)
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
    target = db.get(Patient, target_id)
    appt = create_appointment(db, patient.practice_id, target, starts_at=body.starts_at,
                              consultation_type=body.consultation_type,
                              practitioner_id=body.practitioner_id, source=source)
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}",
                 action="create", entity="appointment", entity_id=appt.id)
    db.commit()
    return appt


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel(appointment_id: str, patient: Me, db: DB):
    appt = db.get(Appointment, appointment_id)
    if appt is None or appt.patient_id not in _allowed_patient_ids(db, patient):
        raise HTTPException(404, "Appointment not found")
    if appt.status not in (AppointmentStatus.booked, AppointmentStatus.confirmed):
        raise HTTPException(409, "This appointment can no longer be cancelled online")
    appt.status = AppointmentStatus.cancelled
    audit.record(db, practice_id=patient.practice_id, actor=f"patient:{patient.id}",
                 action="cancel", entity="appointment", entity_id=appt.id)
    db.commit()
    return appt
