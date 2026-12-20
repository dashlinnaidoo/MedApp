"""Scanned documents for staff: medical aid cards, prescriptions, sick notes.

Reception, nurses and doctors scan or photograph paper documents straight
into the patient's file from a tablet camera, a phone or a desktop scanner.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from .. import audit
from .. import documents as docs
from ..db import get_db
from ..models import Consultation, DocumentKind, Patient, PatientDocument, Role, StaffUser
from ..schemas import CardScanIn, CardScanOut, DocumentIn, DocumentOut, DocumentRemoveIn
from ..security import FRONT_DESK, require_roles
from .patients import get_patient

router = APIRouter(tags=["documents"])
DB = Annotated[Session, Depends(get_db)]
# Who may scan documents into a patient's file.
Scanner = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
# Billing staff may also look at medical aid cards when sorting out claims.
Viewer = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK, Role.billing_admin))]


def file_response(doc: PatientDocument, patient: Patient) -> Response:
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
    day = (doc.issued_on or doc.created_at.date()).isoformat()
    name = f"{doc.kind.value.replace('_', '-')}-{patient.first_name}-{patient.last_name}-{day}"
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in name)
    return Response(
        content=doc.content, media_type=doc.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{safe}.{ext[doc.content_type]}"',
            # Medical documents must not be kept in shared browser caches.
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _get_doc(db: Session, user: StaffUser, document_id: str) -> PatientDocument:
    doc = db.get(PatientDocument, document_id)
    if doc is None or doc.practice_id != user.practice_id or doc.removed_at is not None:
        raise HTTPException(404, "Document not found")
    return doc


@router.post("/patients/{patient_id}/documents", response_model=DocumentOut, status_code=201)
def scan_document(patient_id: str, body: DocumentIn, user: Scanner, db: DB):
    patient = get_patient(db, user.practice_id, patient_id)
    if body.consultation_id:
        c = db.get(Consultation, body.consultation_id)
        if c is None or c.practice_id != user.practice_id or c.patient_id != patient.id:
            raise HTTPException(404, "Consultation not found")
    doc = docs.build(body, practice_id=user.practice_id, patient_id=patient.id,
                     actor=f"staff:{user.id}", actor_name=user.full_name,
                     consultation_id=body.consultation_id)
    db.add(doc)
    db.flush()
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="create",
                 entity="document", entity_id=doc.id,
                 detail={"kind": doc.kind.value, "patient_id": patient.id})
    db.commit()
    return docs.to_out(doc, docs.staff_can_open(user.role, doc.kind))


@router.post("/patients/{patient_id}/medical-aid-card", response_model=CardScanOut, status_code=201)
def scan_medical_aid_card(patient_id: str, body: CardScanIn, user: Scanner, db: DB):
    """Save a photo of the patient's medical aid card and read the details off it.
    The details only fill in the form; staff check them and save the patient as usual."""
    doc = scan_document(patient_id, DocumentIn(kind=DocumentKind.medical_aid_card,
                                               data_base64=body.data_base64, title=body.side), user, db)
    details, message = docs.read_card_details(db.get(PatientDocument, doc.id))
    return CardScanOut(document=doc, details=details, message=message)


@router.get("/patients/{patient_id}/documents", response_model=list[DocumentOut])
def list_documents(patient_id: str, user: Viewer, db: DB, kind: DocumentKind | None = None,
                   consultation_id: str | None = None):
    patient = get_patient(db, user.practice_id, patient_id)
    rows = docs.active_for(db, [patient.id])
    if consultation_id:
        rows = [d for d in rows if d.consultation_id == consultation_id]
    if kind:
        rows = [d for d in rows if d.kind == kind]
    if user.role == Role.billing_admin:
        rows = [d for d in rows if d.kind == DocumentKind.medical_aid_card]
    return [docs.to_out(d, docs.staff_can_open(user.role, d.kind)) for d in rows]


@router.get("/documents/{document_id}/file")
def open_document(document_id: str, user: Viewer, db: DB):
    doc = _get_doc(db, user, document_id)
    if not docs.staff_can_open(user.role, doc.kind):
        raise HTTPException(403, "Only doctors and nurses can open scanned prescriptions")
    patient = db.get(Patient, doc.patient_id)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="view",
                 entity="document", entity_id=doc.id, detail={"kind": doc.kind.value})
    db.commit()
    return file_response(doc, patient)


@router.post("/documents/{document_id}/remove", status_code=204)
def remove_document(document_id: str, body: DocumentRemoveIn, user: Scanner, db: DB):
    """Hide a document scanned by mistake. It is kept, with who removed it and why."""
    doc = _get_doc(db, user, document_id)
    if not docs.staff_can_open(user.role, doc.kind) and doc.uploaded_by != f"staff:{user.id}":
        raise HTTPException(403, "Your role cannot remove this document")
    docs.mark_removed(doc, f"staff:{user.id}", body.reason)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="remove",
                 entity="document", entity_id=doc.id, detail={"reason": body.reason})
    db.commit()
