import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .. import audit, readiness
from ..db import get_db
from ..models import Appointment, AppointmentStatus, Patient, Role, StaffUser
from ..phone import normalise_za_mobile
from ..schemas import (
    MedicalAidVerifyIn,
    PatientCreated,
    PatientIn,
    PatientOut,
    StaffPatientUpdate,
    ToVerifyOut,
)
from ..security import FRONT_DESK, require_roles
from ..services import ensure_number_free, find_duplicates
from ..tasks import close_verify_aid

router = APIRouter(prefix="/patients", tags=["patients"])
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
# Reception and billing check medical aid details against the card.
Verifier = Annotated[StaffUser, Depends(require_roles(
    Role.receptionist, Role.billing_admin, Role.practice_manager))]
MEDICAL_AID_FIELDS = ("medical_aid_scheme", "medical_aid_plan", "medical_aid_number", "dependant_code")


SHARED_NUMBER = (
    "{name} already signs in with this cellphone number. Use the patient's own number. If they share "
    "a phone, leave the cellphone number empty, choose \"Via a family member or caregiver\" and put the "
    "shared number there.")


def apply_changes(p: Patient, changes: dict) -> None:
    """Save changed fields. A change to any medical aid detail means reception
    must check the card again."""
    if any(k in changes and (changes[k] or None) != (getattr(p, k) or None) for k in MEDICAL_AID_FIELDS):
        p.medical_aid_verified_at = None
        p.medical_aid_verified_by = None
    for k, v in changes.items():
        setattr(p, k, v)
DB = Annotated[Session, Depends(get_db)]


def get_patient(db: Session, practice_id: str, patient_id: str) -> Patient:
    p = db.get(Patient, patient_id)
    if p is None or p.practice_id != practice_id:
        raise HTTPException(404, "Patient not found")
    return p


@router.post("", response_model=PatientCreated, status_code=201)
def register_patient(body: PatientIn, user: Staff, db: DB):
    """Reception registers a patient, e.g. one with no phone or internet."""
    dupes = find_duplicates(db, user.practice_id, body)
    data = body.model_dump(exclude={"popia_consent"})
    data["mobile_number"] = normalise_za_mobile(body.mobile_number)
    data["proxy_mobile"] = normalise_za_mobile(body.proxy_mobile)
    if body.guardian_patient_id:
        get_patient(db, user.practice_id, body.guardian_patient_id)
    else:
        ensure_number_free(db, user.practice_id, data["mobile_number"], SHARED_NUMBER)
    p = Patient(**data, practice_id=user.practice_id, registered_by_staff=True)
    if body.popia_consent:
        p.popia_consent_at = datetime.now(timezone.utc)
    db.add(p)
    db.flush()
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="create",
                 entity="patient", entity_id=p.id)
    db.commit()
    return PatientCreated(patient=p, possible_duplicates=dupes)


@router.get("", response_model=list[PatientOut])
def search_patients(user: Staff, db: DB, q: Annotated[str, Query(min_length=2)]):
    # Names in any order ("Nkosi Thabo"), and numbers however they're typed:
    # "082 000 0003" finds +27820000003.
    words = q.lower().split()
    if not words:
        return []
    joined = "".join(words)
    full_name = func.lower(Patient.first_name + " " + Patient.last_name)
    matches = [
        and_(*(full_name.contains(w, autoescape=True) for w in words)),
        func.lower(Patient.id_number).contains(joined, autoescape=True),
        func.lower(Patient.medical_aid_number).contains(joined, autoescape=True),
    ]
    phone = re.sub(r"[^\d]", "", q)
    if len(phone) >= 3 and re.fullmatch(r"[\d\s+()-]+", q):
        matches.append(Patient.mobile_number.contains(phone))
        if phone.startswith("0"):
            matches.append(Patient.mobile_number.startswith("+27" + phone[1:]))
    stmt = (
        select(Patient)
        .where(Patient.practice_id == user.practice_id, or_(*matches))
        .order_by(Patient.last_name, Patient.first_name)
        .limit(25)
    )
    return list(db.scalars(stmt))


@router.get("/duplicates", response_model=list[PatientOut])
def check_duplicates(user: Staff, db: DB, first_name: str = "", last_name: str = "",
                     date_of_birth: date | None = None, id_number: str | None = None):
    """Look for an existing file before registering, so reception doesn't create a second one."""
    if not id_number and not (first_name and last_name and date_of_birth):
        return []
    probe = SimpleNamespace(first_name=first_name, last_name=last_name,
                            date_of_birth=date_of_birth, id_number=id_number)
    return find_duplicates(db, user.practice_id, probe)


@router.get("/to-verify", response_model=list[ToVerifyOut])
def to_verify(user: Verifier, db: DB, days: int = 7):
    """Patients coming in over the next week whose medical aid hasn't been
    checked against their card yet, soonest first."""
    now = datetime.now(timezone.utc)
    rows = db.scalars(select(Appointment).join(Patient).where(
        Appointment.practice_id == user.practice_id,
        Appointment.starts_at >= now - timedelta(hours=12),
        Appointment.starts_at <= now + timedelta(days=days),
        Appointment.status.in_((AppointmentStatus.booked, AppointmentStatus.confirmed,
                                AppointmentStatus.checked_in, AppointmentStatus.with_nurse,
                                AppointmentStatus.ready_for_doctor, AppointmentStatus.with_doctor)),
        Patient.medical_aid_verified_at.is_(None),
    ).order_by(Appointment.starts_at)).all()
    seen: set[str] = set()
    out = []
    for a in rows:
        if a.patient_id in seen:
            continue
        seen.add(a.patient_id)
        p = a.patient
        out.append(ToVerifyOut(patient=p, appointment_id=a.id, starts_at=a.starts_at,
                               has_medical_aid=bool(p.medical_aid_number)))
    return out


@router.post("/{patient_id}/medical-aid/verify", response_model=PatientOut)
def verify_medical_aid(patient_id: str, body: MedicalAidVerifyIn, user: Verifier, db: DB):
    """Reception confirms the medical aid details match the card (and, where the
    practice does this, that the scheme confirmed the member is active)."""
    p = get_patient(db, user.practice_id, patient_id)
    if body.verified and not (p.medical_aid_scheme and p.medical_aid_number):
        raise HTTPException(422, "Add the medical aid name and member number first")
    p.medical_aid_verified_at = datetime.now(timezone.utc) if body.verified else None
    p.medical_aid_verified_by = user.full_name if body.verified else None
    if body.verified:
        close_verify_aid(db, p, user.id)
        readiness.refresh_patient(db, p, user.id)
    audit.record(db, practice_id=user.practice_id, actor=user.id,
                 action="verify_medical_aid" if body.verified else "unverify_medical_aid",
                 entity="patient", entity_id=p.id)
    db.commit()
    return p


@router.get("/{patient_id}", response_model=PatientOut)
def get_one(patient_id: str, user: Staff, db: DB):
    p = get_patient(db, user.practice_id, patient_id)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="view",
                 entity="patient", entity_id=p.id)
    db.commit()
    return p


@router.get("/{patient_id}/dependants", response_model=list[PatientOut])
def dependants(patient_id: str, user: Staff, db: DB):
    get_patient(db, user.practice_id, patient_id)
    stmt = select(Patient).where(
        Patient.practice_id == user.practice_id, Patient.guardian_patient_id == patient_id
    )
    return list(db.scalars(stmt))


@router.patch("/{patient_id}", response_model=PatientOut)
def update_patient(patient_id: str, body: StaffPatientUpdate, user: Staff, db: DB):
    p = get_patient(db, user.practice_id, patient_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.pop("popia_consent", None):
        changes["popia_consent_at"] = p.popia_consent_at or datetime.now(timezone.utc)
    for k in ("mobile_number", "proxy_mobile"):
        if k in changes:
            changes[k] = normalise_za_mobile(changes[k])
    if p.guardian_patient_id is None and changes.get("mobile_number") != p.mobile_number:
        ensure_number_free(db, user.practice_id, changes.get("mobile_number"), SHARED_NUMBER, ignore_id=p.id)
    apply_changes(p, changes)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="update",
                 entity="patient", entity_id=p.id, detail={"fields": sorted(changes)})
    db.commit()
    return p
