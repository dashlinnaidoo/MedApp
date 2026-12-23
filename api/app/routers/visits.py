"""The end of a visit: what reception sees once the doctor has signed, sending
the claim, and calendar links for patients.

Reception reads the doctor's notes and billing instructions so it can bill
correctly. Every view is audited.
"""

import hmac
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, claims
from .. import calendar as cal
from ..billing import account_holder, to_out
from ..claim_schemas import ClaimSentIn
from ..db import get_db
from ..models import (
    Appointment,
    AppointmentStatus,
    Consultation,
    ConsultationStatus,
    Invoice,
    InvoiceStatus,
    Patient,
    Practice,
    Role,
    StaffUser,
)
from ..realtime import hub
from ..schemas import FrontDeskVisitOut, InvoiceOut
from ..security import require_roles
from ..services import day_bounds

router = APIRouter(tags=["end of visit"])
DB = Annotated[Session, Depends(get_db)]
FrontDesk = Annotated[StaffUser, Depends(require_roles(
    Role.receptionist, Role.billing_admin, Role.practice_manager))]


@router.get("/front-desk/visits", response_model=list[FrontDeskVisitOut])
def signed_visits(user: FrontDesk, db: DB, day: Annotated[datetime | None, Query()] = None):
    """Visits the doctor signed on this day, newest first, with the notes and how to bill."""
    start, end = day_bounds(day or datetime.now(timezone.utc))
    rows = db.scalars(select(Consultation).where(
        Consultation.practice_id == user.practice_id,
        Consultation.status == ConsultationStatus.signed,
        Consultation.signed_at >= start, Consultation.signed_at <= end,
    ).order_by(Consultation.signed_at.desc())).all()
    out = []
    for c in rows:
        p = db.get(Patient, c.patient_id)
        holder = account_holder(db, p)
        inv = db.scalar(select(Invoice).where(Invoice.consultation_id == c.id))
        out.append(FrontDeskVisitOut(
            consultation_id=c.id, appointment_id=c.appointment_id, patient_id=p.id,
            patient_name=f"{p.first_name} {p.last_name}", doctor_name=c.practitioner_name,
            signed_at=c.signed_at, notes=c.notes or "", symptoms=c.symptoms,
            diagnoses=c.diagnoses, procedures=c.procedures, bill_to=c.bill_to,
            billing_note=c.billing_note or "", procedures_note=c.procedures_note or "",
            sick_note_days=c.sick_note_days,
            follow_up=c.follow_up, medical_aid_scheme=holder.medical_aid_scheme,
            medical_aid_plan=holder.medical_aid_plan, medical_aid_number=holder.medical_aid_number,
            dependant_code=p.dependant_code,
            medical_aid_verified=holder.medical_aid_verified_at is not None,
            invoice=to_out(db, inv) if inv else None,
        ))
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="view",
                 entity="front_desk_visits", entity_id=start.date().isoformat())
    db.commit()
    return out


def _draft_or_approved(db: Session, user: StaffUser, invoice_id: str) -> Invoice:
    inv = db.get(Invoice, invoice_id)
    if inv is None or inv.practice_id != user.practice_id:
        raise HTTPException(404, "Invoice not found")
    claims.lock_for_payment(db, inv)
    if inv.status == InvoiceStatus.void:
        raise HTTPException(409, "This invoice was voided")
    if not inv.lines:
        raise HTTPException(422, "Add the price list items first, from the procedures the doctor wrote.")
    if inv.status == InvoiceStatus.draft:
        inv.status = InvoiceStatus.approved
        inv.approved_by, inv.approved_at = user.id, datetime.now(timezone.utc)
    return inv


@router.post("/invoices/{invoice_id}/send-to-medical-aid", response_model=InvoiceOut)
def send_to_medical_aid(invoice_id: str, user: FrontDesk, db: DB, body: ClaimSentIn | None = None):
    """Finalise the invoice and record that staff sent the claim to the patient's
    medical aid themselves. MediFlow doesn't send anything to a scheme.
    """
    inv = db.get(Invoice, invoice_id)
    if inv is None or inv.practice_id != user.practice_id:
        raise HTTPException(404, "Invoice not found")
    try:
        claims.mark_sent(db, claims.ensure_claim(db, inv), user, **(body or ClaimSentIn()).model_dump())
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    hub.notify(user.practice_id, {"type": "invoice.changed", "id": inv.id})
    return to_out(db, inv)


@router.post("/invoices/{invoice_id}/bill-patient", response_model=InvoiceOut)
def bill_patient(invoice_id: str, user: FrontDesk, db: DB):
    """Finalise the invoice for the patient to pay at the desk (private patients,
    or when the doctor said not to claim)."""
    inv = _draft_or_approved(db, user, invoice_id)
    if inv.claim_status != "not_submitted":
        raise HTTPException(409, "This invoice was already claimed. Decide what happens to it under Claims.")
    inv.medical_aid_estimate_cents = 0
    claims.billed_to_patient(db, inv, user)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="bill_patient",
                 entity="invoice", entity_id=inv.id)
    db.commit()
    hub.notify(user.practice_id, {"type": "invoice.changed", "id": inv.id})
    return to_out(db, inv)


@router.get("/calendar/{appointment_id}.ics", include_in_schema=False)
def calendar_file(appointment_id: str, t: str, db: DB):
    """Add-to-calendar file, linked from reminders and the apps. No sign-in:
    the signature in the link is the permission, and the file says nothing
    about why the patient is coming."""
    if not hmac.compare_digest(t, cal.signature(appointment_id)):
        raise HTTPException(404, "Not found")
    appt = db.get(Appointment, appointment_id)
    if appt is None:
        raise HTTPException(404, "Not found")
    practice = db.get(Practice, appt.practice_id)
    body = cal.ics(appointment_id=appt.id, starts_at=appt.starts_at, minutes=appt.duration_minutes,
                   practice_name=practice.name, address=practice.address, reference=appt.reference,
                   cancelled=appt.status == AppointmentStatus.cancelled)
    return Response(body, media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'inline; filename="appointment.ics"',
                             "Cache-Control": "no-store"})
