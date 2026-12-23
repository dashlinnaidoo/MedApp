"""Repeat prescriptions, for patients and for the doctor who decides."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, repeats
from ..checkout import full_name, rx_line
from ..followup import repeats as repeat_ids
from ..models import Consultation, ConsultationStatus, Patient, RepeatRequest, Role, StaffUser
from ..schemas_checkout import (
    MyRepeatOut,
    MyRepeatsOut,
    PastVisitOut,
    RepeatApproveIn,
    RepeatDeclineIn,
    RepeatIn,
    RepeatMedicineOut,
    RepeatOut,
    RepeatVisitIn,
)
from ..security import CLINICAL, require_roles
from .portal import DB, Me, _allowed_patient_ids

router = APIRouter(tags=["repeat prescriptions"])
Clinician = Annotated[StaffUser, Depends(require_roles(*CLINICAL))]
Doctor = Annotated[StaffUser, Depends(require_roles(Role.doctor))]


# --- the patient ----------------------------------------------------------------


def _mine(db: Session, r: RepeatRequest) -> MyRepeatOut:
    return MyRepeatOut(
        id=r.id,
        patient_name=full_name(db.get(Patient, r.patient_id)),
        medicine=r.prescription.get("medicine", ""),
        asked_at=r.created_at,
        status=r.status,
        message=r.decision_note,
        decided_at=r.decided_at,
        visit_id=r.consultation_id,
        new_visit_id=r.new_consultation_id,
    )


@router.get("/portal/repeats", response_model=MyRepeatsOut)
def my_repeats(patient: Me, db: DB):
    family = _allowed_patient_ids(db, patient)
    requests = db.scalars(
        select(RepeatRequest)
        .where(RepeatRequest.patient_id.in_(family))
        .order_by(RepeatRequest.created_at.desc())
        .limit(20)
    )
    out = MyRepeatsOut(
        medicines=[
            RepeatMedicineOut(
                visit_id=m.visit.id,
                patient_id=m.visit.patient_id,
                patient_name=full_name(db.get(Patient, m.visit.patient_id)),
                medicine=m.rx["medicine"],
                line=rx_line(m.rx),
                doctor_name=m.visit.practitioner_name,
                prescribed_on=m.visit.signed_at,
                repeats_left=m.left,
                asked=m.open_request is not None,
            )
            for m in repeats.medicines(db, family)
        ],
        requests=[_mine(db, r) for r in requests],
    )
    audit.record(
        db,
        practice_id=patient.practice_id,
        actor=f"patient:{patient.id}",
        action="view",
        entity="repeats",
        entity_id=patient.id,
    )
    db.commit()
    return out


@router.post("/portal/repeats", response_model=MyRepeatOut, status_code=201)
def ask(body: RepeatIn, patient: Me, db: DB):
    family = _allowed_patient_ids(db, patient)
    req = repeats.ask(db, patient, family, body.visit_id, body.medicine, body.note)
    db.commit()
    return _mine(db, req)


# --- the doctor -----------------------------------------------------------------


def _get(db: Session, user: StaffUser, request_id: str) -> RepeatRequest:
    r = db.get(RepeatRequest, request_id)
    if r is None or r.practice_id != user.practice_id:
        raise HTTPException(404, "Request not found")
    return r


def _history(db: Session, patient_id: str) -> list[PastVisitOut]:
    repeated = set(db.scalars(repeat_ids()))
    rows = db.scalars(
        select(Consultation)
        .where(Consultation.patient_id == patient_id, Consultation.status == ConsultationStatus.signed)
        .order_by(Consultation.signed_at.desc())
        .limit(6)
    )
    return [
        PastVisitOut(
            seen_on=c.signed_at,
            doctor_name=c.practitioner_name,
            diagnoses=[d.get("description") or d["code"] for d in c.diagnoses],
            medicines=[rx_line(r) for r in c.prescriptions],
            repeat=c.id in repeated,
        )
        for c in rows
    ]


def _for_doctor(db: Session, r: RepeatRequest) -> RepeatOut:
    p, root = db.get(Patient, r.patient_id), db.get(Consultation, r.consultation_id)
    by = db.get(StaffUser, r.decided_by) if r.decided_by else None
    return RepeatOut(
        id=r.id,
        status=r.status,
        patient_id=p.id,
        patient_name=full_name(p),
        date_of_birth=p.date_of_birth,
        asked_by_name=full_name(db.get(Patient, r.requested_by_id)),
        asked_at=r.created_at,
        note=r.note,
        line=rx_line(r.prescription),
        instructions=r.prescription.get("instructions") or "",
        prescribed_on=root.signed_at,
        prescribed_by=root.practitioner_name,
        repeats_left=repeats.left(db, r),
        warnings=repeats.warnings(db, r) if r.status == "requested" else [],
        allergies=p.allergies or [],
        chronic_conditions=p.chronic_conditions or [],
        history=_history(db, p.id),
        decided_by_name=by.full_name if by else "",
        decided_at=r.decided_at,
        message=r.decision_note,
        new_visit_id=r.new_consultation_id,
    )


@router.get("/repeats/{request_id}", response_model=RepeatOut)
def one(request_id: str, user: Clinician, db: DB):
    r = _get(db, user, request_id)
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="view",
        entity="repeat_request",
        entity_id=r.id,
    )
    db.commit()
    return _for_doctor(db, r)


@router.post("/repeats/{request_id}/approve", response_model=RepeatOut)
def approve(request_id: str, body: RepeatApproveIn, user: Doctor, db: DB):
    r = repeats.approve(db, _get(db, user, request_id), user, body.confirm)
    db.commit()
    return _for_doctor(db, r)


@router.post("/repeats/{request_id}/decline", response_model=RepeatOut)
def decline(request_id: str, body: RepeatDeclineIn, user: Doctor, db: DB):
    r = repeats.decline(db, _get(db, user, request_id), user, body.message)
    db.commit()
    return _for_doctor(db, r)


@router.post("/repeats/{request_id}/ask-visit", response_model=RepeatOut)
def ask_visit(request_id: str, body: RepeatVisitIn, user: Doctor, db: DB):
    r = repeats.ask_visit(db, _get(db, user, request_id), user, body.message)
    db.commit()
    return _for_doctor(db, r)
