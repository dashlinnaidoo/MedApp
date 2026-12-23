"""Tests the doctor is waiting for. Clinical: doctors and nurses only."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import expected
from ..db import get_db
from ..models import Consultation, ExpectedResult, PatientResult, Role, StaffUser
from ..schemas_checkout import ExpectedIn, ExpectedOut, MatchIn, MatchOut
from ..security import CLINICAL, require_roles
from ..services import reserve_patient
from .patients import get_patient

router = APIRouter(tags=["expected results"])
DB = Annotated[Session, Depends(get_db)]
Clinician = Annotated[StaffUser, Depends(require_roles(*CLINICAL))]
Doctor = Annotated[StaffUser, Depends(require_roles(Role.doctor))]


def _expected(db: Session, user: StaffUser, expected_id: str) -> ExpectedResult:
    e = db.get(ExpectedResult, expected_id)
    if e is None or e.practice_id != user.practice_id:
        raise HTTPException(404, "Test not found")
    return e


def _result(db: Session, user: StaffUser, result_id: str) -> PatientResult:
    r = db.get(PatientResult, result_id)
    if r is None or r.practice_id != user.practice_id or r.removed_at is not None:
        raise HTTPException(404, "Result not found")
    return r


@router.post("/consultations/{consultation_id}/expected-results", response_model=ExpectedOut, status_code=201)
def add(consultation_id: str, body: ExpectedIn, user: Doctor, db: DB):
    c = db.get(Consultation, consultation_id)
    if c is None or c.practice_id != user.practice_id:
        raise HTTPException(404, "Consultation not found")
    reserve_patient(db, c.patient_id)
    e = expected.add(db, user, c.patient_id, c.id, body.kind, body.description, body.due_on)
    db.commit()
    return e


@router.get("/patients/{patient_id}/expected-results", response_model=list[ExpectedOut])
def waiting(patient_id: str, user: Clinician, db: DB):
    """What this patient's results are still being waited for, the first due first."""
    return expected.waiting(db, get_patient(db, user.practice_id, patient_id).id)


@router.get("/results/{result_id}/expected", response_model=list[MatchOut])
def possible(result_id: str, user: Clinician, db: DB):
    """Tests this result could be the answer to, the likely ones first."""
    rows = expected.possible(db, _result(db, user, result_id))
    return [MatchOut(**ExpectedOut.model_validate(e).model_dump(), likely=likely) for e, likely in rows]


@router.post("/expected-results/{expected_id}/match", response_model=ExpectedOut)
def match(expected_id: str, body: MatchIn, user: Clinician, db: DB):
    e = expected.match(db, user, _expected(db, user, expected_id), _result(db, user, body.result_id))
    db.commit()
    return e


@router.post("/expected-results/{expected_id}/cancel", response_model=ExpectedOut)
def cancel(expected_id: str, user: Clinician, db: DB):
    e = expected.cancel(db, user, _expected(db, user, expected_id))
    db.commit()
    return e
