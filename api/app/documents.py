"""Scanned documents: checking uploads and deciding who may open what."""

import base64
import binascii
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import DocumentKind, PatientDocument, Role
from .schemas import CardDetailsOut, DocumentIn, DocumentOut

MAX_BYTES = 10 * 1024 * 1024

# The file type is worked out from the bytes themselves, never from what the
# client claims, so a renamed script or web page can't be stored as a "photo".
_SIGNATURES: list[tuple[bytes, str]] = [
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"%PDF-", "application/pdf"),
]

# Which staff roles may open each kind of document. Reception can scan a
# prescription at the front desk but, like other clinical records, only
# doctors and nurses open it. Sick notes stay with the front desk so
# reception can give the patient or their employer a copy.
CAN_OPEN: dict[DocumentKind, set[Role]] = {
    DocumentKind.medical_aid_card: {Role.receptionist, Role.nurse, Role.doctor, Role.practice_manager,
                                    Role.billing_admin},
    DocumentKind.sick_note: {Role.receptionist, Role.nurse, Role.doctor, Role.practice_manager},
    DocumentKind.prescription: {Role.nurse, Role.doctor},
    DocumentKind.lab_report: {Role.nurse, Role.doctor},
    DocumentKind.radiology_report: {Role.nurse, Role.doctor},
}

# Reports behind blood and radiology results reach patients only through a
# released result, never in the patient's document list.
RESULT_KINDS = {DocumentKind.lab_report, DocumentKind.radiology_report}


def staff_can_open(role: Role, kind: DocumentKind) -> bool:
    return role == Role.system_admin or role in CAN_OPEN[kind]


def sniff(data: bytes) -> str:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    for sig, mime in _SIGNATURES:
        if data.startswith(sig):
            return mime
    raise HTTPException(415, "Please upload a photo (JPEG, PNG or WebP) or a PDF")


def decode(body: DocumentIn) -> tuple[bytes, str]:
    raw = body.data_base64
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    if len(raw) > MAX_BYTES * 4 // 3 + 8:
        raise HTTPException(413, "That file is too big. The limit is 10 MB.")
    try:
        data = base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "The file could not be read. Please try again.")
    if not data:
        raise HTTPException(422, "The file is empty")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "That file is too big. The limit is 10 MB.")
    return data, sniff(data)


def check_dates(body: DocumentIn) -> None:
    if body.covers_from and body.covers_to and body.covers_to < body.covers_from:
        raise HTTPException(422, "The sick note can't end before it starts")


def build(body: DocumentIn, *, practice_id: str, patient_id: str, actor: str,
          actor_name: str, consultation_id: str | None = None) -> PatientDocument:
    check_dates(body)
    data, mime = decode(body)
    sick = body.kind == DocumentKind.sick_note
    return PatientDocument(
        practice_id=practice_id, patient_id=patient_id, kind=body.kind,
        title=body.title.strip(), note=body.note.strip(), issued_on=body.issued_on,
        covers_from=body.covers_from if sick else None, covers_to=body.covers_to if sick else None,
        content_type=mime, size_bytes=len(data), content=data,
        uploaded_by=actor, uploaded_by_name=actor_name, consultation_id=consultation_id,
    )


def active_for(db: Session, patient_ids: set[str] | list[str]) -> list[PatientDocument]:
    stmt = (select(PatientDocument)
            .where(PatientDocument.patient_id.in_(patient_ids), PatientDocument.removed_at.is_(None))
            .order_by(PatientDocument.created_at.desc()))
    return list(db.scalars(stmt))


def to_out(doc: PatientDocument, can_open: bool = True) -> DocumentOut:
    out = DocumentOut.model_validate(doc)
    out.can_open = can_open
    return out


def mark_removed(doc: PatientDocument, actor: str, reason: str) -> None:
    doc.removed_at = datetime.now(timezone.utc)
    doc.removed_by = actor
    doc.removed_reason = reason


def read_card_details(doc: PatientDocument) -> tuple[CardDetailsOut | None, str]:
    """Reads a freshly scanned medical aid card. Returns the details (or None) and a
    message for the person. Reading never blocks saving the scan itself."""
    from .card_reader import CardReaderUnavailable, read_card

    try:
        details = read_card(doc.content, doc.content_type)
    except CardReaderUnavailable as e:
        return None, f"Card saved. {e} Please type the details."
    if details is None:
        return None, "Card saved, but it couldn't be read. Try a sharper photo, or type the details."
    d = details
    if not (d.medical_aid_scheme or d.medical_aid_plan or d.medical_aid_number):
        return None, "Card saved, but no details could be read. Try the other side, or type them."
    return details, "Read from the card. Please check the details, then press Save."
