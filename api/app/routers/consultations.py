from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, claims, icd10
from ..billing import account_holder, draft_from_consultation
from ..consultation_save import (
    check_base,
    claim_version,
    keep_unsaved,
    keep_version,
    refuse_autosave_when_signed,
)
from ..db import get_db
from ..follow_up import set_follow_up
from ..models import (
    Appointment,
    AppointmentStatus,
    Consultation,
    ConsultationStatus,
    ConsultationVersion,
    Patient,
    Role,
    StaffUser,
)
from ..notifications import notify_patient
from ..realtime import hub
from ..schemas import ConsultationOut, ConsultationStart, ConsultationUpdate, SignIn, VersionOut
from ..security import CLINICAL, require_roles
from ..services import ensure_doctor_free, reserve_patient
from ..visit_flow import stamp
from .patients import get_patient

router = APIRouter(tags=["consultations"])
DB = Annotated[Session, Depends(get_db)]
Clinician = Annotated[StaffUser, Depends(require_roles(*CLINICAL))]
Doctor = Annotated[StaffUser, Depends(require_roles(Role.doctor))]

FIELDS = ("vitals", "symptoms", "examination", "diagnoses", "procedures", "treatment_plan",
          "prescriptions", "follow_up", "sick_note_days", "sick_note_from", "sick_note_fitness",
          "sick_note_show_diagnosis", "notes", "patient_summary", "bill_to", "billing_note",
          "procedures_note")
# Nurses prepare the patient; diagnosis, treatment and prescriptions are the doctor's.
NURSE_FIELDS = {"vitals", "symptoms"}


def _snapshot(c: Consultation) -> dict:
    snap = {f: getattr(c, f) for f in FIELDS}
    if snap["sick_note_from"] is not None:
        snap["sick_note_from"] = snap["sick_note_from"].isoformat()
    return snap


def build_patient_summary(c: Consultation) -> str:
    """A plain summary for the patient when the doctor didn't write one."""
    parts = []
    if c.diagnoses:
        found = "; ".join(d.get("description") or d["code"] for d in c.diagnoses)
        parts.append(f"What we found: {found}.")
    if c.treatment_plan.strip():
        parts.append("What to do: " + c.treatment_plan.strip())
    if c.prescriptions:
        meds = []
        for r in c.prescriptions:
            how = " ".join(x for x in (r.get("dose"), (r.get("frequency") or "").lower()) if x)
            dur = f" for {r['duration']}" if r.get("duration") else ""
            meds.append(f"{r['medicine']}{', ' + how if how else ''}{dur}")
        parts.append("Medicine: " + "; ".join(meds) + ".")
    if c.sick_note_days:
        parts.append(f"Sick note: {c.sick_note_days} day{'s' if c.sick_note_days > 1 else ''} off work.")
    if c.follow_up.strip():
        parts.append("Follow-up: " + c.follow_up.strip() + ".")
    return "\n".join(parts) or "Thank you for your visit."


def tidy_prescriptions(rows: list[dict]) -> list[dict]:
    """Drop lines the doctor added but never filled in, and refuse one with a
    dose but no medicine, so nothing nameless reaches the patient or pharmacy."""
    typed = ("medicine", "dose", "frequency", "duration", "quantity", "instructions")
    filled = [r for r in rows if any((r.get(k) or "").strip() for k in typed)]
    if any(not (r.get("medicine") or "").strip() for r in filled):
        raise HTTPException(422, "One of the medicines has no name. Type the medicine, or remove that line.")
    return filled


def _get(db: Session, practice_id: str, cid: str) -> Consultation:
    c = db.get(Consultation, cid)
    if c is None or c.practice_id != practice_id:
        raise HTTPException(404, "Consultation not found")
    return c


@router.get("/icd10")
def search_icd10(q: Annotated[str, Query(min_length=1)], user: Clinician):
    return icd10.search(q)


def _advance(db: Session, appt: Appointment, user: StaffUser) -> None:
    """Opening the consultation moves the patient along: to the nurse, or to the doctor."""
    before = (AppointmentStatus.checked_in, AppointmentStatus.booked, AppointmentStatus.confirmed)
    if user.role == Role.doctor and appt.status in (*before, AppointmentStatus.with_nurse,
                                                    AppointmentStatus.ready_for_doctor):
        ensure_doctor_free(db, user.id, appt)
        stamp(appt, AppointmentStatus.with_doctor)
        appt.practitioner_id = user.id
    elif user.role != Role.doctor and appt.status in before:
        stamp(appt, AppointmentStatus.with_nurse)


@router.post("/consultations", response_model=ConsultationOut, status_code=201)
def start(body: ConsultationStart, user: Clinician, db: DB):
    appt = None
    if body.appointment_id:
        appt = db.get(Appointment, body.appointment_id)
        if appt is None or appt.practice_id != user.practice_id:
            raise HTTPException(404, "Appointment not found")
        # The nurse and the doctor can open a visit at the same moment. The second one waits
        # here, so both work in one record.
        reserve_patient(db, appt.patient_id)
        existing = db.scalar(select(Consultation).where(Consultation.appointment_id == appt.id))
        if existing:
            # The nurse usually opens it first for the vitals; the doctor carries on in it.
            old = appt.status
            _advance(db, appt, user)
            if user.role == Role.doctor and existing.practitioner_id is None:
                existing.practitioner_id = user.id
            db.commit()
            if appt.status != old:
                hub.notify(user.practice_id, {"type": "queue.changed"})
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
    if appt:
        _advance(db, appt, user)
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
    changes = body.model_dump(exclude_unset=True, mode="json",
                              exclude={"amendment_reason", "autosave", "base_version"})
    if user.role == Role.nurse and set(changes) - NURSE_FIELDS:
        raise HTTPException(403, "Nurses can record vitals and symptoms only")
    if body.autosave:
        refuse_autosave_when_signed(c)
    check_base(c, body.base_version)
    if body.autosave and not changes:
        return c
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
    if c.status == ConsultationStatus.signed and "prescriptions" in changes:
        changes["prescriptions"] = tidy_prescriptions(changes["prescriptions"] or [])
    if changes.get("sick_note_from"):
        changes["sick_note_from"] = body.sick_note_from
    before, read, asked, paid_by = _snapshot(c), c.version, (c.follow_up or "").strip(), c.bill_to
    claim_version(db, c, version=read)  # holds the row, so what was read is what is changed
    keep_unsaved(db, c, before, user.id)
    c.version = read + 1
    # A summary the app wrote follows the changes. One the doctor wrote is only changed by the doctor.
    own_words = (c.patient_summary or "") != build_patient_summary(c)
    for k, v in changes.items():
        setattr(c, k, v)
    if c.status == ConsultationStatus.signed and "patient_summary" not in changes and not own_words:
        c.patient_summary = build_patient_summary(c)
    keep_version(db, c, _snapshot(c), user.id, autosave=body.autosave, reason=body.amendment_reason)
    audit.record(db, practice_id=user.practice_id, actor=user.id,
                 action="amend" if c.status == ConsultationStatus.signed
                 else "autosave" if body.autosave else "update",
                 entity="consultation", entity_id=c.id, detail={"fields": sorted(changes)})
    if c.status == ConsultationStatus.signed:
        inv = draft_from_consultation(db, c, keep_lines="procedures" not in changes)
        if inv is not None and c.bill_to != paid_by:
            claims.bill_to_changed(db, inv, c.bill_to, user)
        if (c.follow_up or "").strip() != asked:
            set_follow_up(db, c, user.id)
    db.commit()
    return c


@router.post("/consultations/{cid}/sign", response_model=ConsultationOut)
def sign(cid: str, user: Doctor, db: DB, body: SignIn | None = None):
    """Doctor signs off the notes. This creates the draft invoice for billing
    to review (spec 4.4) and completes the appointment."""
    c = _get(db, user.practice_id, cid)
    if c.status == ConsultationStatus.signed:
        raise HTTPException(409, "Already signed")
    check_base(c, body.base_version if body else None)
    patient = db.get(Patient, c.patient_id)
    member = patient.medical_aid_number or (account_holder(db, patient).medical_aid_number)
    claiming = c.bill_to == "medical_aid" or (c.bill_to is None and bool(member))
    if not c.diagnoses and claiming:
        # Every medical aid claim needs an ICD-10 code; private visits don't.
        raise HTTPException(422, "Add a diagnosis (ICD-10) before signing: the medical aid needs one to pay. "
                                 "Or set Bill to \"Patient pays\" or \"No charge\".")
    prescriptions = tidy_prescriptions(c.prescriptions)
    # A double click sends two sign requests at once. Only the first one through
    # here signs, so there is one invoice and the patient gets one message. Notes that
    # somebody saved in the meantime haven't been read by this doctor, so they stop it too.
    claim_version(db, c, status=ConsultationStatus.signed)
    c.prescriptions = prescriptions
    c.signed_at = datetime.now(timezone.utc)
    c.signed_by = user.id
    c.practitioner_id = c.practitioner_id or user.id
    if not (c.patient_summary or "").strip():
        c.patient_summary = build_patient_summary(c)
    keep_unsaved(db, c, _snapshot(c))
    draft_from_consultation(db, c)
    set_follow_up(db, c, user.id)
    if c.appointment_id:
        appt = db.get(Appointment, c.appointment_id)
        stamp(appt, AppointmentStatus.completed)
    # The message only says the summary is ready; the details are in the app or
    # portal, behind the patient's sign-in (spec 4.7).
    notify_patient(db, patient, "Your visit summary",
                   f"Your visit summary from {user.full_name} is ready in the MediFlow app "
                   "or on the patient website.", {"type": "visit_summary", "consultation_id": c.id})
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="sign",
                 entity="consultation", entity_id=c.id)
    db.commit()
    hub.notify(user.practice_id, {"type": "visit.signed", "id": c.id})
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
