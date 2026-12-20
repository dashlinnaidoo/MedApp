from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import Patient, StaffUser
from ..phone import normalise_za_mobile
from ..schemas import PatientCreated, PatientIn, PatientOut, PatientUpdate
from ..security import FRONT_DESK, require_roles
from ..services import find_duplicates

router = APIRouter(prefix="/patients", tags=["patients"])
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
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
    like = f"%{q.lower()}%"
    stmt = (
        select(Patient)
        .where(
            Patient.practice_id == user.practice_id,
            or_(
                func.lower(Patient.first_name + " " + Patient.last_name).like(like),
                Patient.id_number.like(like),
                Patient.mobile_number.like(like),
                Patient.medical_aid_number.like(like),
            ),
        )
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
def update_patient(patient_id: str, body: PatientUpdate, user: Staff, db: DB):
    p = get_patient(db, user.practice_id, patient_id)
    changes = body.model_dump(exclude_unset=True)
    for k in ("mobile_number", "proxy_mobile"):
        if k in changes:
            changes[k] = normalise_za_mobile(changes[k])
    for k, v in changes.items():
        setattr(p, k, v)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="update",
                 entity="patient", entity_id=p.id, detail={"fields": sorted(changes)})
    db.commit()
    return p
