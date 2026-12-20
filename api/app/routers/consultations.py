from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, icd10
from ..billing import draft_from_consultation
from ..db import get_db
from ..models import (
    Appointment,
    AppointmentStatus,
    Consultation,
    ConsultationStatus,
    ConsultationVersion,
    Role,
    StaffUser,
)
from ..realtime import hub
from ..schemas import ConsultationOut, ConsultationStart, ConsultationUpdate, VersionOut
from ..security import CLINICAL, require_roles
from .patients import get_patient

router = APIRouter(tags=["consultations"])
DB = Annotated[Session, Depends(get_db)]
Clinician = Annotated[StaffUser, Depends(require_roles(*CLINICAL))]
Doctor = Annotated[StaffUser, Depends(require_roles(Role.doctor))]

FIELDS = ("vitals", "symptoms", "examination", "diagnoses", "procedures", "treatment_plan",
          "prescriptions", "follow_up", "sick_note_days", "sick_note_from", "sick_note_fitness",
          "sick_note_show_diagnosis")
# Nurses prepare the patient; diagnosis, treatment and prescriptions are the doctor's.
NURSE_FIELDS = {"vitals", "symptoms"}


def _snapshot(c: Consultation) -> dict:
    snap = {f: getattr(c, f) for f in FIELDS}
    if snap["sick_note_from"] is not None:
        snap["sick_note_from"] = snap["sick_note_from"].isoformat()
    return snap


def _get(db: Session, practice_id: str, cid: str) -> Consultation:
    c = db.get(Consultation, cid)
    if c is None or c.practice_id != practice_id:
        raise HTTPException(404, "Consultation not found")
    return c


@router.get("/icd10")
def search_icd10(q: Annotated[str, Query(min_length=1)], user: Clinician):
    return icd10.search(q)


@router.post("/consultations", response_model=ConsultationOut, status_code=201)
def start(body: ConsultationStart, user: Clinician, db: DB):
    appt = None
    if body.appointment_id:
        appt = db.get(Appointment, body.appointment_id)
        if appt is None or appt.practice_id != user.practice_id:
            raise HTTPException(404, "Appointment not found")
        existing = db.scalar(select(Consultation).where(Consultation.appointment_id == appt.id))
        if existing:
            return existing
        patient_id = appt.patient_id
    elif body.patient_id:
        patient_id = get_patient(db, user.practice_id, body.patient_id).id
    else:
        raise HTTPException(422, "Give an appointment or a patient")

    c = Consultation(practice_id=user.practice_id, patient_id=patient_id,
                     appointment_id=appt.id if appt else None,
                     practitioner_id=user.id if user.role == Role.doctor else
                     (appt.practitioner_id if appt else None))
    db.add(c)
    if appt and appt.status in (AppointmentStatus.checked_in, AppointmentStatus.booked,
                                AppointmentStatus.confirmed):
        appt.status = (AppointmentStatus.with_doctor if user.role == Role.doctor
                       else AppointmentStatus.with_nurse)
    db.flush()
    db.add(ConsultationVersion(consultation_id=c.id, version=1, snapshot=_snapshot(c),
                               edited_by=user.id))
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="create",
                 entity="consultation", entity_id=c.id)
    db.commit()
    hub.notify(user.practice_id, {"type": "queue.changed"})
    return c


@router.get("/consultations/{cid}", response_model=ConsultationOut)
def get_one(cid: str, user: Clinician, db: DB):
    c = _get(db, user.practice_id, cid)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="view",
                 entity="consultation", entity_id=c.id)
    db.commit()
    return c


@router.patch("/consultations/{cid}", response_model=ConsultationOut)
def update(cid: str, body: ConsultationUpdate, user: Clinician, db: DB):
    c = _get(db, user.practice_id, cid)
    changes = body.model_dump(exclude_unset=True, exclude={"amendment_reason"}, mode="json")
    if user.role == Role.nurse and set(changes) - NURSE_FIELDS:
        raise HTTPException(403, "Nurses can record vitals and symptoms only")
    if c.status == ConsultationStatus.signed:
        if user.role != Role.doctor:
            raise HTTPException(403, "Only a doctor can amend a signed consultation")
        if not body.amendment_reason:
            raise HTTPException(422, "Give a reason for amending a signed consultation")
    for d in changes.get("diagnoses", []):
        if not icd10.is_valid(d["code"]):
            raise HTTPException(422, f"Unknown ICD-10 code {d['code']}")
        if not d.get("description"):
            d["description"] = icd10.search(d["code"], 1)[0]["description"]
    if changes.get("sick_note_from"):
        changes["sick_note_from"] = body.sick_note_from
    for k, v in changes.items():
        setattr(c, k, v)
    c.version += 1
    db.add(ConsultationVersion(consultation_id=c.id, version=c.version, snapshot=_snapshot(c),
                               edited_by=user.id, reason=body.amendment_reason))
    audit.record(db, practice_id=user.practice_id, actor=user.id,
                 action="amend" if c.status == ConsultationStatus.signed else "update",
                 entity="consultation", entity_id=c.id, detail={"fields": sorted(changes)})
    if c.status == ConsultationStatus.signed:
        draft_from_consultation(db, c)
    db.commit()
    return c


@router.post("/consultations/{cid}/sign", response_model=ConsultationOut)
def sign(cid: str, user: Doctor, db: DB):
    """Doctor signs off the notes. This creates the draft invoice for billing
    to review (spec 4.4) and completes the appointment."""
    c = _get(db, user.practice_id, cid)
    if c.status == ConsultationStatus.signed:
        raise HTTPException(409, "Already signed")
    if not c.diagnoses:
        raise HTTPException(422, "Add at least one diagnosis (ICD-10) before signing")
    c.status = ConsultationStatus.signed
    c.signed_at = datetime.now(timezone.utc)
    c.signed_by = user.id
    c.practitioner_id = c.practitioner_id or user.id
    draft_from_consultation(db, c)
    if c.appointment_id:
        appt = db.get(Appointment, c.appointment_id)
        appt.status = AppointmentStatus.completed
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="sign",
                 entity="consultation", entity_id=c.id)
    db.commit()
    hub.notify(user.practice_id, {"type": "queue.changed"})
    return c


@router.get("/consultations/{cid}/versions", response_model=list[VersionOut])
def versions(cid: str, user: Clinician, db: DB):
    _get(db, user.practice_id, cid)
    return db.scalars(select(ConsultationVersion).where(ConsultationVersion.consultation_id == cid)
                      .order_by(ConsultationVersion.version)).all()


@router.get("/patients/{patient_id}/consultations", response_model=list[ConsultationOut])
def timeline(patient_id: str, user: Clinician, db: DB):
    """The patient's medical timeline, newest first."""
    get_patient(db, user.practice_id, patient_id)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="view",
                 entity="patient_timeline", entity_id=patient_id)
    db.commit()
    return db.scalars(select(Consultation).where(Consultation.patient_id == patient_id)
                      .order_by(Consultation.created_at.desc())).all()
