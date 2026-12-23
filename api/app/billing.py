"""Billing rules shared by the consultation and billing routers."""

import calendar
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .claim_schemas import ReceiptOut
from .config import get_settings
from .models import (
    Consultation,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    Patient,
    Payment,
    PaymentMethod,
    Practice,
    StaffUser,
    Tariff,
)
from .schemas import InvoiceLineOut, InvoiceOut, PaymentOut

WITH_MEDICAL_AID = ("submitted", "pending", "accepted", "rejected", "partially_paid")


def next_invoice_number(db: Session, practice_id: str) -> str:
    # One after the highest number used, not a count: a draft is deleted when a
    # visit turns out to be no charge, and a count would then repeat a number.
    # Two visits signed at the same moment wait for each other here.
    db.flush()
    db.execute(update(Practice).where(Practice.id == practice_id).values(name=Practice.name)
               .execution_options(synchronize_session=False))
    prefix = f"INV-{datetime.now(timezone.utc):%Y}-"
    last = db.scalar(select(func.max(Invoice.number)).where(Invoice.practice_id == practice_id,
                                                            Invoice.number.like(prefix + "%")))
    return f"{prefix}{int(last.removeprefix(prefix)) + 1 if last else 1:05d}"


def account_holder(db: Session, patient: Patient) -> Patient:
    return db.get(Patient, patient.guardian_patient_id) if patient.guardian_patient_id else patient


def estimate_medical_aid(db: Session, inv: Invoice, bill_to: str | None) -> int:
    """The part to claim. After a benefit check it is what the scheme said it
    covers. Before one, the whole amount is claimed, which says nothing about what
    the scheme will pay (see ``claims.split_basis``). The doctor can say the
    patient pays privately (e.g. not covered, or asked not to claim)."""
    from .claims import estimate

    if bill_to == "private":
        return 0
    e = estimate(db, db.get(Patient, inv.patient_id), total_cents(inv))
    return total_cents(inv) if e.basis == "not_checked" else e.aid_cents


def draft_from_consultation(db: Session, c: Consultation, *, keep_lines: bool = False) -> Invoice | None:
    """Build (or rebuild) the draft invoice for a consultation.

    Clinical codes are copied as recorded. They are never changed to get a
    claim paid (spec 4.5). When the doctor marks the visit "no charge", there
    is no invoice. ``keep_lines`` leaves the items on an existing draft alone,
    e.g. ones reception added from the doctor's typed procedures.
    """
    inv = db.scalar(select(Invoice).where(Invoice.consultation_id == c.id))
    if inv is not None and inv.status != InvoiceStatus.draft:
        return inv
    if c.bill_to == "no_charge":
        if inv is not None:
            from .claims import forget

            forget(db, inv)
            db.delete(inv)
        return None
    patient = db.get(Patient, c.patient_id)
    if inv is None:
        inv = Invoice(practice_id=c.practice_id, patient_id=c.patient_id,
                      account_holder_id=account_holder(db, patient).id,
                      consultation_id=c.id, number=next_invoice_number(db, c.practice_id))
        db.add(inv)
        keep_lines = False
    tariffs = {t.code: t for t in db.scalars(select(Tariff).where(Tariff.practice_id == c.practice_id))}
    if not keep_lines:
        inv.lines.clear()
    for p in [] if keep_lines else c.procedures:
        t = tariffs.get(p["code"])
        inv.lines.append(InvoiceLine(
            code=p["code"], description=p.get("description") or (t.description if t else p["code"]),
            quantity=p.get("quantity", 1), unit_cents=t.amount_cents if t else 0))
    inv.icd10_codes = [d["code"] for d in c.diagnoses]
    # Staff can adjust this estimate on the invoice.
    inv.medical_aid_estimate_cents = estimate_medical_aid(db, inv, c.bill_to)
    return inv


def awaiting_medical_aid(inv: Invoice) -> int:
    """The unpaid part of a claim that was sent. The patient isn't asked for it
    while the scheme is busy, nor after a rejection or a short payment until
    staff decide that the patient owes it (``claims.settle``)."""
    if inv.status != InvoiceStatus.approved or inv.claim_status not in WITH_MEDICAL_AID:
        return 0
    claimed = min(inv.medical_aid_estimate_cents, total_cents(inv))
    return max(0, min(total_cents(inv) - paid_cents(inv), claimed - aid_paid_cents(inv)))


def to_be_claimed(inv: Invoice) -> int:
    """The unpaid part of an approved invoice that the practice still has to claim."""
    if inv.status != InvoiceStatus.approved or inv.claim_status != "not_submitted":
        return 0
    claim = min(inv.medical_aid_estimate_cents, total_cents(inv))
    return max(0, min(total_cents(inv) - paid_cents(inv), claim - aid_paid_cents(inv)))


def owed_now(inv: Invoice) -> int:
    """What the patient should pay today: nothing that a medical aid may still pay."""
    if inv.status != InvoiceStatus.approved:
        return 0
    return max(0, total_cents(inv) - paid_cents(inv) - awaiting_medical_aid(inv) - to_be_claimed(inv))


def total_cents(inv: Invoice) -> int:
    return sum(line.quantity * line.unit_cents for line in inv.lines)


def paid_cents(inv: Invoice) -> int:
    return sum(p.amount_cents for p in inv.payments)


def aid_paid_cents(inv: Invoice) -> int:
    return sum(p.amount_cents for p in inv.payments if p.method == PaymentMethod.medical_aid)


def to_out(db: Session, inv: Invoice) -> InvoiceOut:
    from .claims import split_basis

    p = db.get(Patient, inv.patient_id)
    total, paid = total_cents(inv), paid_cents(inv)
    return InvoiceOut(
        id=inv.id, number=inv.number, patient_id=inv.patient_id,
        patient_name=f"{p.first_name} {p.last_name}", account_holder_id=inv.account_holder_id,
        consultation_id=inv.consultation_id, status=inv.status.value,
        icd10_codes=inv.icd10_codes or [],
        lines=[InvoiceLineOut.model_validate(line) for line in inv.lines],
        payments=[PaymentOut(id=x.id, amount_cents=x.amount_cents, method=x.method.value,
                             reference=x.reference, received_at=x.received_at) for x in inv.payments],
        total_cents=total, paid_cents=paid,
        balance_cents=0 if inv.status == InvoiceStatus.void else total - paid,
        medical_aid_estimate_cents=min(inv.medical_aid_estimate_cents, total),
        patient_estimate_cents=max(total - inv.medical_aid_estimate_cents, 0),
        awaiting_medical_aid_cents=awaiting_medical_aid(inv), to_send_medical_aid_cents=to_be_claimed(inv),
        estimate_basis=split_basis(db, inv),
        claim_status=inv.claim_status, claim_note=inv.claim_note,
        service_date=(served := service_date(db, inv)), claim_deadline=add_months(served, 4),
        created_at=inv.created_at,
    )


def service_date(db: Session, inv: Invoice) -> date:
    """The day the patient was seen: the consultation's, else the invoice's."""
    c = db.get(Consultation, inv.consultation_id) if inv.consultation_id else None
    when = c.created_at if c else inv.created_at
    tz = ZoneInfo(get_settings().practice_timezone)
    return when.astimezone(tz).date() if when.tzinfo else when.date()


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def receipt(db: Session, payment: Payment) -> ReceiptOut:
    """Proof of one payment. It never says why the patient came."""
    inv = payment.invoice
    p, holder = db.get(Patient, inv.patient_id), db.get(Patient, inv.account_holder_id)
    staff = db.get(StaffUser, payment.received_by)
    return ReceiptOut(
        id=payment.id, number=f"R-{payment.id[:8].upper()}", practice=db.get(Practice, inv.practice_id),
        invoice_number=inv.number, patient_name=f"{p.first_name} {p.last_name}",
        account_holder_name=f"{holder.first_name} {holder.last_name}", service_date=service_date(db, inv),
        amount_cents=payment.amount_cents, method=payment.method.value, reference=payment.reference,
        received_at=payment.received_at, received_by_name=staff.full_name if staff else "",
        invoice_total_cents=total_cents(inv))
