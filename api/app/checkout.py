"""A finished visit as the patient sees it. Everything is read from the existing records,
so an amended visit always shows its current version."""

from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import billing, claims, documents, followup
from .models import (
    AuditLog,
    Consultation,
    ConsultationStatus,
    Invoice,
    InvoiceStatus,
    Patient,
    PatientDocument,
    PaymentMethod,
    Practice,
    RepeatRequest,
)
from .scheduling import local_day
from .schemas import InvoiceLineOut
from .schemas_checkout import (
    BillOut,
    CertificateOut,
    CheckoutDocumentOut,
    CheckoutOut,
    FollowUpOut,
    MedicineOut,
    PatientInvoiceOut,
    PrescriptionOut,
    VisitDocumentOut,
)

# Changing one of these is worth telling the patient about. Staff notes and billing aren't.
SEEN_BY_PATIENT = {
    "diagnoses",
    "treatment_plan",
    "prescriptions",
    "follow_up",
    "follow_up_due",
    "patient_summary",
    "sick_note_days",
    "sick_note_from",
    "sick_note_fitness",
    "sick_note_show_diagnosis",
}
REFUSED = "Your medical aid didn't approve this claim. The practice is looking into it."


def full_name(p: Patient) -> str:
    return f"{p.first_name} {p.last_name}"


def rx_line(r: dict) -> str:
    """"Amoxicillin 500mg, 1 capsule oral three times a day for 7 days" (as rxLine on the website)."""
    how = " ".join(
        x for x in (r.get("dose"), (r.get("route") or "").lower(), (r.get("frequency") or "").lower()) if x
    )
    line = ", ".join(x for x in (r.get("medicine"), how) if x)
    return f"{line} for {r['duration']}" if r.get("duration") else line


def visit_of(db: Session, family: set[str], visit_id: str) -> Consultation:
    """A signed visit of this family. Anything else isn't there."""
    c = db.get(Consultation, visit_id)
    if c is None or c.patient_id not in family or c.status != ConsultationStatus.signed:
        raise HTTPException(404, "Visit not found")
    return c


def invoice_of(db: Session, c: Consultation) -> Invoice | None:
    return db.scalar(select(Invoice).where(Invoice.consultation_id == c.id))


def bill(db: Session, viewer: Patient, c: Consultation) -> BillOut:
    inv = invoice_of(db, c)
    if inv is None:
        return BillOut(state="no_charge" if c.bill_to == "no_charge" else "being_prepared")
    if inv.account_holder_id != viewer.id:
        return BillOut(state="other_account")
    if inv.status == InvoiceStatus.void:
        return BillOut(state="cancelled")
    if inv.status == InvoiceStatus.draft:
        return BillOut(state="being_prepared")
    claim = claims.claim_for(db, inv)
    words = ""
    if claim is not None and claim.status != "closed":
        words = REFUSED if claim.status == "rejected" else claims.portal_status(claim)
    return BillOut(
        state="ready",
        number=inv.number,
        total_cents=billing.total_cents(inv),
        to_send_cents=billing.to_be_claimed(inv),
        with_medical_aid_cents=billing.awaiting_medical_aid(inv),
        paid_cents=billing.paid_cents(inv),
        owed_cents=billing.owed_now(inv),
        claim_status=words,
    )


def _updated_at(db: Session, c: Consultation):
    changes = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.practice_id == c.practice_id,
            AuditLog.entity == "consultation",
            AuditLog.entity_id == c.id,
            AuditLog.action == "amend",
        )
        .order_by(AuditLog.id.desc())
    )
    return next((a.at for a in changes if SEEN_BY_PATIENT & set((a.detail or {}).get("fields", []))), None)


def _documents(db: Session, c: Consultation, inv: Invoice | None) -> list[CheckoutDocumentOut]:
    """``inv`` is only given when this person may see the account."""
    out = []
    if inv is not None:
        out.append(CheckoutDocumentOut(kind="invoice", id=c.id, title=f"Invoice {inv.number}"))
    if c.prescriptions:
        out.append(CheckoutDocumentOut(kind="prescription", id=c.id, title="Prescription"))
    if c.sick_note_days:
        out.append(CheckoutDocumentOut(kind="certificate", id=c.id, title="Medical certificate (sick note)"))
    for x in inv.payments if inv is not None else []:
        name = "Credit note" if x.method == PaymentMethod.credit_note else "Receipt"
        when = f"{local_day(x.received_at):%d %b %Y}".lstrip("0")
        out.append(CheckoutDocumentOut(kind="receipt", id=x.id, title=f"{name}, {when}"))
    for d in db.scalars(
        select(PatientDocument)
        .where(PatientDocument.consultation_id == c.id, PatientDocument.removed_at.is_(None))
        .order_by(PatientDocument.created_at)
    ):
        if d.kind not in documents.RESULT_KINDS:
            title = d.title or d.kind.value.replace("_", " ").capitalize()
            out.append(CheckoutDocumentOut(kind="scan", id=d.id, title=f"{title} (scanned)"))
    return out


def _follow_up(db: Session, c: Consultation) -> FollowUpOut | None:
    text = c.follow_up.strip()
    plain = text.lower().rstrip(".")
    if c.follow_up_due is None and plain in ("", "none needed"):
        return None
    coming = followup.coming_visit(db, c.patient_id)
    nothing = c.follow_up_due is None and plain in followup.NOTHING_TO_BOOK
    done = coming is not None or nothing or followup.seen_since(db, c)
    return FollowUpOut(
        text=text,
        due=c.follow_up_due,
        booked_for=coming.starts_at if coming else None,
        book=None if done else followup.follow_up_booking(db, c),
    )


def checkout(db: Session, viewer: Patient, c: Consultation) -> CheckoutOut:
    money = bill(db, viewer, c)
    repeat = db.scalar(select(RepeatRequest.id).where(RepeatRequest.new_consultation_id == c.id))
    return CheckoutOut(
        id=c.id,
        kind="repeat" if repeat else "visit",
        patient_id=c.patient_id,
        patient_name=full_name(db.get(Patient, c.patient_id)),
        doctor_name=c.practitioner_name,
        seen_on=c.signed_at or c.created_at,
        updated_at=_updated_at(db, c),
        summary=c.patient_summary or "",
        medicines=[
            MedicineOut(
                medicine=r.get("medicine", ""),
                line=rx_line(r),
                instructions=r.get("instructions") or "",
                repeats=r.get("repeats") or 0,
            )
            for r in c.prescriptions
        ],
        documents=_documents(db, c, invoice_of(db, c) if money.state == "ready" else None),
        follow_up=_follow_up(db, c),
        bill=money,
    )


# --- documents to print -------------------------------------------------------


def _certificate(c: Consultation) -> CertificateOut:
    first = c.sick_note_from or local_day(c.signed_at or c.created_at)
    agreed = bool(c.sick_note_show_diagnosis) and bool(c.diagnoses)
    return CertificateOut(
        examined_at=c.created_at,
        fitness=c.sick_note_fitness or "unfit",
        days=c.sick_note_days,
        first_day=first,
        last_day=first + timedelta(days=c.sick_note_days - 1),
        illness="; ".join(d.get("description") or d["code"] for d in c.diagnoses) if agreed else None,
    )


def _invoice(db: Session, viewer: Patient, c: Consultation) -> PatientInvoiceOut:
    inv, money = invoice_of(db, c), bill(db, viewer, c)
    holder = db.get(Patient, inv.account_holder_id)
    aid = [x for x in (holder.medical_aid_scheme, holder.medical_aid_plan, holder.medical_aid_number) if x]
    return PatientInvoiceOut(
        number=inv.number,
        account_holder_name=full_name(holder),
        medical_aid=", ".join(aid) if inv.medical_aid_estimate_cents else "",
        service_date=billing.service_date(db, inv),
        icd10_codes=inv.icd10_codes or [],
        lines=[InvoiceLineOut.model_validate(line) for line in inv.lines],
        total_cents=money.total_cents,
        paid_cents=money.paid_cents,
        to_send_cents=money.to_send_cents,
        with_medical_aid_cents=money.with_medical_aid_cents,
        owed_cents=money.owed_cents,
    )


def visit_document(db: Session, viewer: Patient, c: Consultation, kind: str) -> VisitDocumentOut:
    """One document of a visit, with only what belongs on it."""
    there = {
        "invoice": bill(db, viewer, c).state == "ready",
        "prescription": bool(c.prescriptions),
        "certificate": bool(c.sick_note_days),
    }
    if not there.get(kind):
        raise HTTPException(404, "This visit doesn't have that document")
    patient = db.get(Patient, c.patient_id)
    out = VisitDocumentOut(
        kind=kind,
        practice=db.get(Practice, c.practice_id),
        patient=patient,
        doctor_name=c.practitioner_name,
        doctor_qualification=c.practitioner_qualification,
        doctor_hpcsa_number=c.practitioner_hpcsa_number,
        issued_on=c.signed_at or c.created_at,
    )
    if kind == "prescription":
        out.prescription = PrescriptionOut(lines=c.prescriptions, allergies=patient.allergies or [])
    elif kind == "certificate":
        out.certificate = _certificate(c)
    else:
        out.invoice = _invoice(db, viewer, c)
        out.issued_on = invoice_of(db, c).approved_at or out.issued_on
    return out
