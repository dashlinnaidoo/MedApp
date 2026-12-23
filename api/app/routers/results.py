"""Blood (lab) results and radiology reports for staff.

Doctors and nurses capture results from the lab or radiology report, with an
optional scan of the report. A doctor reviews each result, then releases it
to the patient with a plain-language message. Patients are told that results
are ready, never the values themselves (spec section 4.7).
"""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, expected
from .. import documents as docs
from .. import results_catalogue as cat
from ..db import get_db
from ..models import DocumentKind, Patient, PatientResult, ResultKind, Role, StaffUser
from ..notifications import notify_patient
from ..schemas import DocumentIn, DocumentRemoveIn, ResultIn, ResultOut, ResultReleaseIn
from ..security import CLINICAL, current_user, require_roles
from ..tasks import close_tasks, open_task
from .patients import get_patient

router = APIRouter(tags=["results"])
DB = Annotated[Session, Depends(get_db)]
# Results are clinical records: doctors and nurses only.
Clinician = Annotated[StaffUser, Depends(require_roles(*CLINICAL))]
Doctor = Annotated[StaffUser, Depends(require_roles(Role.doctor))]


def _flagged_values(body: ResultIn, patient: Patient) -> list[dict]:
    rows = []
    for v in body.values:
        a = cat.analyte(v.code) if v.code else None
        if v.code and a is None:
            raise HTTPException(422, f"Unknown test code: {v.code}")
        if a is None and not v.name.strip():
            raise HTTPException(422, "Give each result a test name")
        low, high = v.low, v.high
        if a is not None and low is None and high is None:
            low, high = cat.default_range(a, patient.sex)
        rows.append({
            "code": v.code,
            "name": v.name.strip() or a.name,
            "value": v.value,
            "unit": v.unit.strip() or (a.unit if a else ""),
            "low": low,
            "high": high,
            "flag": cat.flag(v.value, low, high, v.code or None),
        })
    return rows


def _lab_finding(values: list[dict]) -> str:
    flags = {v["flag"] for v in values}
    if flags & {"LL", "HH"}:
        return "urgent"
    if flags & {"L", "H"}:
        return "abnormal"
    return "normal"


def to_out(db: Session, r: PatientResult) -> ResultOut:
    out = ResultOut.model_validate(r)
    p = db.get(Patient, r.patient_id)
    out.patient_name = f"{p.first_name} {p.last_name}" if p else ""
    if r.reviewed_by:
        reviewer = db.get(StaffUser, r.reviewed_by)
        out.reviewed_by_name = reviewer.full_name if reviewer else ""
    return out


def _get(db: Session, user: StaffUser, result_id: str) -> PatientResult:
    r = db.get(PatientResult, result_id)
    if r is None or r.practice_id != user.practice_id or r.removed_at is not None:
        raise HTTPException(404, "Result not found")
    return r


def _close_review(db: Session, user: StaffUser, r: PatientResult, outcome: str) -> None:
    close_tasks(db, user.practice_id, f"result_review:{r.id}", outcome=outcome, actor=user.id)


@router.get("/results/catalogue")
def catalogue(_: Annotated[StaffUser, Depends(current_user)]):
    """Dropdown options: lab panels with tests and ranges, labs, modalities, body regions."""
    return cat.catalogue()


@router.post("/patients/{patient_id}/results", response_model=ResultOut, status_code=201)
def add_result(patient_id: str, body: ResultIn, user: Clinician, db: DB):
    patient = get_patient(db, user.practice_id, patient_id)
    r = PatientResult(
        practice_id=user.practice_id, patient_id=patient.id, kind=body.kind,
        taken_on=body.taken_on, provider=body.provider.strip(), reference=body.reference.strip(),
        comment=body.comment.strip(), entered_by=user.id,
    )
    if body.kind == ResultKind.lab:
        if not body.values:
            raise HTTPException(422, "Add at least one test result")
        r.panel = body.panel.strip()
        r.values = _flagged_values(body, patient)
        r.finding = _lab_finding(r.values)
        doc_kind = DocumentKind.lab_report
    else:
        if not body.modality or not body.body_region:
            raise HTTPException(422, "Choose the type of scan and the part of the body")
        if not (body.impression.strip() or body.report.strip()):
            raise HTTPException(422, "Add the radiologist's impression or report")
        r.modality, r.body_region = body.modality, body.body_region
        r.laterality, r.radiologist = body.laterality, body.radiologist.strip()
        r.report, r.impression = body.report.strip(), body.impression.strip()
        r.finding = body.finding or "normal"
        doc_kind = DocumentKind.radiology_report

    if body.data_base64:
        doc = docs.build(DocumentIn(kind=doc_kind, data_base64=body.data_base64, title=r.title,
                                    issued_on=body.taken_on),
                         practice_id=user.practice_id, patient_id=patient.id,
                         actor=f"staff:{user.id}", actor_name=user.full_name)
        db.add(doc)
        db.flush()
        r.document_id = doc.id

    # A doctor who captures a result has reviewed it.
    if user.role == Role.doctor:
        r.reviewed_by, r.reviewed_at = user.id, datetime.now(timezone.utc)
    db.add(r)
    db.flush()
    if r.reviewed_at is None:
        urgent = r.finding == "urgent"
        open_task(db, user.practice_id, "result_review", f"Review {r.title} for {patient.first_name} "
                  f"{patient.last_name}", role="doctor", dedupe_key=f"result_review:{r.id}",
                  priority="urgent" if urgent else "normal", patient_id=patient.id, related=("result", r.id),
                  due_at=r.created_at + timedelta(hours=2 if urgent else 48),
                  link=f"/patients/{patient.id}#results",
                  created_by=user.id)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="create",
                 entity="result", entity_id=r.id,
                 detail={"kind": r.kind.value, "patient_id": patient.id})
    db.commit()
    return to_out(db, r)


@router.get("/patients/{patient_id}/results", response_model=list[ResultOut])
def list_results(patient_id: str, user: Clinician, db: DB, kind: ResultKind | None = None):
    patient = get_patient(db, user.practice_id, patient_id)
    stmt = (select(PatientResult)
            .where(PatientResult.patient_id == patient.id, PatientResult.removed_at.is_(None))
            .order_by(PatientResult.taken_on.desc(), PatientResult.created_at.desc()))
    if kind:
        stmt = stmt.where(PatientResult.kind == kind)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="view",
                 entity="results", entity_id=patient.id)
    db.commit()
    return [to_out(db, r) for r in db.scalars(stmt)]


@router.get("/results/unreviewed", response_model=list[ResultOut])
def unreviewed(user: Clinician, db: DB):
    """Results a nurse captured that no doctor has looked at yet, for the doctor's inbox."""
    stmt = (select(PatientResult)
            .where(PatientResult.practice_id == user.practice_id,
                   PatientResult.removed_at.is_(None), PatientResult.reviewed_at.is_(None))
            .order_by(PatientResult.created_at))
    return [to_out(db, r) for r in db.scalars(stmt)]


@router.get("/results/recent", response_model=list[ResultOut])
def recent(user: Clinician, db: DB, limit: int = 30):
    """The practice's latest results, newest first, for the doctor's results page."""
    stmt = (select(PatientResult)
            .where(PatientResult.practice_id == user.practice_id, PatientResult.removed_at.is_(None))
            .order_by(PatientResult.created_at.desc()).limit(min(max(limit, 1), 100)))
    return [to_out(db, r) for r in db.scalars(stmt)]


@router.post("/results/{result_id}/review", response_model=ResultOut)
def review(result_id: str, user: Doctor, db: DB):
    r = _get(db, user, result_id)
    r.reviewed_by, r.reviewed_at = user.id, datetime.now(timezone.utc)
    _close_review(db, user, r, "Reviewed")
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="review",
                 entity="result", entity_id=r.id)
    db.commit()
    return to_out(db, r)


@router.post("/results/{result_id}/release", response_model=ResultOut)
def release(result_id: str, body: ResultReleaseIn, user: Doctor, db: DB):
    """Show the result to the patient with a plain-language message."""
    r = _get(db, user, result_id)
    now = datetime.now(timezone.utc)
    if r.reviewed_at is None:
        r.reviewed_by, r.reviewed_at = user.id, now
        _close_review(db, user, r, "Reviewed and shared with the patient")
    first_release = r.released_at is None
    r.released_at, r.patient_flag, r.patient_note = now, body.patient_flag, body.patient_note.strip()
    patient = db.get(Patient, r.patient_id)
    # A child's results go to the parent or guardian who manages their account.
    if patient.guardian_patient_id:
        patient = db.get(Patient, patient.guardian_patient_id) or patient
    if first_release:
        # The message never contains the result itself.
        notify_patient(db, patient, "Your test results are ready",
                       "Your test results are ready. Sign in to the practice app "
                       "or website to see them, or ask at reception.", {"type": "results"})
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="release",
                 entity="result", entity_id=r.id, detail={"patient_flag": body.patient_flag})
    db.commit()
    return to_out(db, r)


@router.post("/results/{result_id}/remove", status_code=204)
def remove(result_id: str, body: DocumentRemoveIn, user: Clinician, db: DB):
    """Hide a result captured in error. It is kept, with the reason."""
    r = _get(db, user, result_id)
    r.removed_at, r.removed_reason = datetime.now(timezone.utc), body.reason
    _close_review(db, user, r, "The result was removed")
    expected.result_removed(db, user, r)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="remove",
                 entity="result", entity_id=r.id, detail={"reason": body.reason})
    db.commit()
