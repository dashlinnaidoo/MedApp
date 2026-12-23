"""Patients create their own account on the phone app or patient website.

1. The patient types their cellphone number and gets a 6-digit code, which
   proves the number is theirs. In demo mode the code is shown on screen and in
   the API window, so any new number can be tried without a real SMS.
2. They fill in their details, scan their medical aid card (read for them),
   and give POPIA consent. The account is created and they are signed in.

A number that already has an account is simply signed in, so this can't be
used to find out who is a patient. Reception still registers patients with
no phone, and walk-ins, on the practice website.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Annotated

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, limits
from .. import documents as docs
from ..config import get_settings
from ..db import get_db
from ..models import DocumentKind, Patient, Practice, SignupCode
from ..notifications import send_sms
from ..phone import normalise_za_mobile
from ..schemas import (
    CardScanIn,
    CodeRequestOut,
    DocumentIn,
    OtpRequestIn,
    OtpVerifyIn,
    SignupCardOut,
    SignupIn,
    SignupVerifyOut,
    TokenOut,
)
from . import portal

router = APIRouter(prefix="/portal/signup", tags=["patient sign-up"])
DB = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)
MAX_ATTEMPTS = 5


def _main_member(db: Session, practice_id: str, mobile: str) -> Patient | None:
    return db.scalar(select(Patient).where(Patient.practice_id == practice_id,
                                           Patient.mobile_number == mobile,
                                           Patient.guardian_patient_id.is_(None)))


def _mobile(raw: str) -> str:
    mobile = normalise_za_mobile(raw)
    if not mobile or len(mobile) < 11:
        raise HTTPException(422, "Please enter a valid cellphone number")
    return mobile


@router.post("/request-code", status_code=202, response_model=CodeRequestOut)
def request_code(body: OtpRequestIn, request: Request, db: DB):
    if db.get(Practice, body.practice_id) is None:
        raise HTTPException(404, "Practice not found")
    mobile = _mobile(body.mobile_number)
    limits.ask_for_code(db, "sign-up", mobile, request)
    code = portal.generate_code()
    db.add(SignupCode(practice_id=body.practice_id, mobile_number=mobile,
                      code_hash=bcrypt.hashpw(code.encode(), bcrypt.gensalt()).decode(),
                      expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)))
    # There's no patient yet, so the SMS is logged against the practice.
    stub = SimpleNamespace(practice_id=body.practice_id, id="signup")
    send_sms(db, stub, mobile, f"Your MediFlow code is {code}. It expires in 10 minutes.")
    db.commit()
    out = CodeRequestOut(detail="We've sent a code to your phone.")
    if get_settings().sms_provider == "console":
        out.dev_code = code
    return out


def _signup_token(rec: SignupCode) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": rec.mobile_number, "practice_id": rec.practice_id, "scope": "signup",
               "sid": rec.id, "iat": now, "exp": now + timedelta(minutes=30)}
    return jwt.encode(payload, get_settings().jwt_secret, algorithm="HS256")


@router.post("/verify", response_model=SignupVerifyOut)
def verify(body: OtpVerifyIn, request: Request, db: DB):
    mobile = _mobile(body.mobile_number)
    attempt = limits.CodeTry(db, "sign-up", mobile, request)
    err = HTTPException(status.HTTP_401_UNAUTHORIZED, "Code is wrong or has expired")
    rec = db.scalars(select(SignupCode).where(
        SignupCode.practice_id == body.practice_id, SignupCode.mobile_number == mobile,
        SignupCode.verified_at.is_(None)).order_by(SignupCode.id.desc())).first()
    if rec is None or rec.attempts >= MAX_ATTEMPTS:
        raise err
    expires = rec.expires_at if rec.expires_at.tzinfo else rec.expires_at.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        raise err
    rec.attempts += 1
    if not bcrypt.checkpw(body.code.encode(), rec.code_hash.encode()):
        db.commit()
        raise err
    rec.verified_at = datetime.now(timezone.utc)
    existing = _main_member(db, body.practice_id, mobile)
    db.commit()
    attempt.succeeded()
    if existing is not None:
        return SignupVerifyOut(existing=True, access_token=portal._patient_token(existing))
    return SignupVerifyOut(existing=False, signup_token=_signup_token(rec))


def signup_session(creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
                   db: DB) -> SignupCode:
    err = HTTPException(status.HTTP_401_UNAUTHORIZED, "Please confirm your number again")
    if creds is None:
        raise err
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise err
    if payload.get("scope") != "signup":
        raise err
    rec = db.get(SignupCode, payload.get("sid"))
    if rec is None or rec.verified_at is None or rec.mobile_number != payload.get("sub"):
        raise err
    return rec


Session_ = Annotated[SignupCode, Depends(signup_session)]


@router.post("/read-card", response_model=SignupCardOut)
def read_card(body: CardScanIn, rec: Session_):
    """Read the medical aid card to fill in the form. Nothing is saved yet: the
    photo is sent again with the finished form."""
    data, mime = docs.decode(DocumentIn(kind=DocumentKind.medical_aid_card, data_base64=body.data_base64))
    details, message = docs.read_card_details(SimpleNamespace(content=data, content_type=mime))
    return SignupCardOut(details=details, message=message)


@router.post("/complete", response_model=TokenOut, status_code=201)
def complete(body: SignupIn, rec: Session_, db: DB):
    if rec.patient_id is not None or _main_member(db, rec.practice_id, rec.mobile_number):
        raise HTTPException(409, "This number already has an account. Please sign in.")
    if not body.popia_consent:
        raise HTTPException(422, "Consent to process your information is required")
    if body.medical_aid_number and not body.medical_aid_scheme:
        raise HTTPException(422, "Please choose your medical aid")
    data = body.model_dump(exclude={"popia_consent", "card_images"})
    data["proxy_mobile"] = normalise_za_mobile(body.proxy_mobile)
    p = Patient(**data, practice_id=rec.practice_id, mobile_number=rec.mobile_number,
                popia_consent_at=datetime.now(timezone.utc), registered_by_staff=False)
    db.add(p)
    db.flush()
    for img in body.card_images:
        doc = docs.build(DocumentIn(kind=DocumentKind.medical_aid_card, data_base64=img.data_base64,
                                    title=img.side),
                         practice_id=rec.practice_id, patient_id=p.id, actor=f"patient:{p.id}",
                         actor_name=f"{p.first_name} {p.last_name} (patient)")
        db.add(doc)
    rec.patient_id = p.id
    audit.record(db, practice_id=rec.practice_id, actor=f"patient:{p.id}", action="self_register",
                 entity="patient", entity_id=p.id, detail={"via": "signup", "cards": len(body.card_images)})
    db.commit()
    return TokenOut(access_token=portal._patient_token(p))


