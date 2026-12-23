"""After the visit, for patients: one page about it, and its documents to print."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from sqlalchemy.orm import Session

from .. import audit, checkout, document_links, followup
from ..models import Appointment, Patient
from ..schemas_checkout import (
    BookAgainOut,
    CheckoutOut,
    DocumentLinkIn,
    DocumentLinkOut,
    DocumentOpenIn,
    OpenedDocumentOut,
    VisitDocumentOut,
)
from .portal import DB, Me, _allowed_patient_ids, my_receipt

router = APIRouter(prefix="/portal", tags=["checkout"])


def seen(db: Session, patient: Patient, entity: str, entity_id: str, **detail) -> None:
    audit.record(
        db,
        practice_id=patient.practice_id,
        actor=f"patient:{patient.id}",
        action="view",
        entity=entity,
        entity_id=entity_id,
        detail=detail,
    )


@router.get("/visits/{visit_id}/checkout", response_model=CheckoutOut)
def visit_checkout(visit_id: str, patient: Me, db: DB):
    c = checkout.visit_of(db, _allowed_patient_ids(db, patient), visit_id)
    out = checkout.checkout(db, patient, c)
    seen(db, patient, "visit_checkout", c.id)
    db.commit()
    return out


@router.get("/book-again", response_model=BookAgainOut)
def book_again(patient: Me, db: DB, visit: str | None = None, appointment: str | None = None):
    """What to fill in on the booking form: the follow-up of a visit, or a visit they missed."""
    family = _allowed_patient_ids(db, patient)
    if visit:
        return followup.follow_up_booking(db, checkout.visit_of(db, family, visit))
    missed = db.get(Appointment, appointment) if appointment else None
    if missed is None or missed.patient_id not in family:
        raise HTTPException(404, "Appointment not found")
    return followup.book_again(
        db, missed.practice_id, missed.patient_id, missed.practitioner_id, missed.consultation_type, None
    )


# --- documents to print ---------------------------------------------------------


def _document(db: Session, patient: Patient, kind: str, id_: str) -> OpenedDocumentOut:
    """What this patient may see today, whether they are signed in or came by a link."""
    if kind == "receipt":
        return OpenedDocumentOut(receipt=my_receipt(id_, patient, db))
    c = checkout.visit_of(db, _allowed_patient_ids(db, patient), id_)
    return OpenedDocumentOut(document=checkout.visit_document(db, patient, c, kind))


@router.get("/visits/{visit_id}/documents/{kind}", response_model=VisitDocumentOut)
def visit_document(
    visit_id: str, kind: Literal["invoice", "prescription", "certificate"], patient: Me, db: DB
):
    out = _document(db, patient, kind, visit_id).document
    seen(db, patient, "visit_document", visit_id, kind=kind)
    db.commit()
    return out


@router.post("/documents/link", response_model=DocumentLinkOut, status_code=201)
def make_link(body: DocumentLinkIn, patient: Me, db: DB):
    """For the phone app, which opens documents in the phone's own browser."""
    _document(db, patient, body.kind, body.id)
    token, expires_at = document_links.make(db, patient, body.kind, body.id)
    db.commit()
    return DocumentLinkOut(path=f"/document#{token}", expires_at=expires_at)


@router.post("/documents/open", response_model=OpenedDocumentOut)
def open_link(body: DocumentOpenIn, db: DB):
    """No sign-in: the secret in the link is the permission. What it shows is checked again."""
    link = document_links.use(db, body.token)
    db.commit()
    if link is None:
        raise HTTPException(
            404, "This link has been used or has run out. Open it again from the visit in the app."
        )
    patient = db.get(Patient, link.patient_id)
    out = _document(db, patient, link.kind, link.document_id)
    seen(db, patient, "visit_document", link.document_id, kind=link.kind, by="link")
    db.commit()
    return out
