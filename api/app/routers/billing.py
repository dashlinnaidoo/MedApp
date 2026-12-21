from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..billing import (
    account_holder,
    estimate_medical_aid,
    next_invoice_number,
    paid_cents,
    to_out,
    total_cents,
)
from ..config import get_settings
from ..db import get_db
from ..models import (
    Consultation,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    Payment,
    PaymentMethod,
    Role,
    StaffUser,
    Tariff,
)
from ..schemas import (
    AgedDebtOut,
    CashUpOut,
    InvoiceLineIn,
    InvoiceOut,
    InvoiceUpdate,
    PaymentIn,
    TariffIn,
    TariffOut,
)
from ..security import require_roles
from ..services import day_bounds
from .patients import get_patient

router = APIRouter(tags=["billing"])
DB = Annotated[Session, Depends(get_db)]
BillingStaff = Annotated[StaffUser, Depends(require_roles(Role.billing_admin, Role.practice_manager))]
# Reception takes payments at the front desk and needs to see balances.
Cashier = Annotated[StaffUser, Depends(require_roles(
    Role.billing_admin, Role.practice_manager, Role.receptionist))]
# The price list: doctors pick from it, and reception adds items to a draft invoice.
PriceList = Annotated[StaffUser, Depends(require_roles(
    Role.billing_admin, Role.practice_manager, Role.receptionist, Role.doctor))]
Approver = Annotated[StaffUser, Depends(require_roles(
    Role.billing_admin, Role.practice_manager, Role.doctor))]


def _inv(db: Session, practice_id: str, invoice_id: str) -> Invoice:
    inv = db.get(Invoice, invoice_id)
    if inv is None or inv.practice_id != practice_id:
        raise HTTPException(404, "Invoice not found")
    return inv


# --- tariffs --------------------------------------------------------------
@router.get("/tariffs", response_model=list[TariffOut])
def list_tariffs(user: PriceList, db: DB):
    return db.scalars(select(Tariff).where(Tariff.practice_id == user.practice_id)
                      .order_by(Tariff.code)).all()


@router.put("/tariffs/{code}", response_model=TariffOut)
def upsert_tariff(code: str, body: TariffIn, user: BillingStaff, db: DB):
    t = db.scalar(select(Tariff).where(Tariff.practice_id == user.practice_id, Tariff.code == code))
    if t is None:
        t = Tariff(practice_id=user.practice_id, code=code)
        db.add(t)
    t.description, t.amount_cents = body.description, body.amount_cents
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="update",
                 entity="tariff", entity_id=code, detail={"amount_cents": body.amount_cents})
    db.commit()
    return t


# --- invoices -------------------------------------------------------------
class ManualInvoiceIn(BaseModel):
    patient_id: str
    lines: list[InvoiceLineIn]


@router.post("/invoices", response_model=InvoiceOut, status_code=201)
def create_invoice(body: ManualInvoiceIn, user: BillingStaff, db: DB):
    """An invoice not tied to a consultation (e.g. a form fee)."""
    patient = get_patient(db, user.practice_id, body.patient_id)
    inv = Invoice(practice_id=user.practice_id, patient_id=patient.id,
                  account_holder_id=account_holder(db, patient).id,
                  number=next_invoice_number(db, user.practice_id),
                  lines=[InvoiceLine(**line.model_dump()) for line in body.lines])
    db.add(inv)
    db.flush()
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="create",
                 entity="invoice", entity_id=inv.id)
    db.commit()
    return to_out(db, inv)


@router.get("/invoices", response_model=list[InvoiceOut])
def list_invoices(user: Cashier, db: DB, status: InvoiceStatus | None = None,
                  patient_id: str | None = None, outstanding: bool = False):
    stmt = select(Invoice).where(Invoice.practice_id == user.practice_id)
    if status:
        stmt = stmt.where(Invoice.status == status)
    if patient_id:
        stmt = stmt.where((Invoice.patient_id == patient_id) | (Invoice.account_holder_id == patient_id))
    out = [to_out(db, i) for i in db.scalars(stmt.order_by(Invoice.created_at.desc()).limit(500))]
    if outstanding:
        out = [i for i in out if i.status == "approved" and i.balance_cents > 0]
    return out


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: str, user: Cashier, db: DB):
    return to_out(db, _inv(db, user.practice_id, invoice_id))


@router.patch("/invoices/{invoice_id}", response_model=InvoiceOut)
def edit_invoice(invoice_id: str, body: InvoiceUpdate, user: Cashier, db: DB):
    """Billing edits a draft freely. Reception adds the price list items for what
    the doctor wrote under "Procedures done", at the price on the list."""
    inv = _inv(db, user.practice_id, invoice_id)
    if inv.status != InvoiceStatus.draft:
        raise HTTPException(409, "Only draft invoices can be edited. Void and re-issue instead.")
    if user.role == Role.receptionist:
        prices = {t.code: t.amount_cents for t in db.scalars(
            select(Tariff).where(Tariff.practice_id == user.practice_id))}
        if body.medical_aid_estimate_cents is not None or any(
                prices.get(line.code) != line.unit_cents for line in body.lines or []):
            raise HTTPException(403, "Reception can add items from the price list only. "
                                     "Ask billing to change a price.")
    if body.lines is not None:
        inv.lines.clear()
        inv.lines.extend(InvoiceLine(**line.model_dump()) for line in body.lines)
    if body.medical_aid_estimate_cents is not None:
        inv.medical_aid_estimate_cents = body.medical_aid_estimate_cents
    elif body.lines is not None:
        c = db.get(Consultation, inv.consultation_id) if inv.consultation_id else None
        inv.medical_aid_estimate_cents = estimate_medical_aid(db, inv, c.bill_to if c else "private")
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="update",
                 entity="invoice", entity_id=inv.id)
    db.commit()
    return to_out(db, inv)


@router.post("/invoices/{invoice_id}/approve", response_model=InvoiceOut)
def approve(invoice_id: str, user: Approver, db: DB):
    inv = _inv(db, user.practice_id, invoice_id)
    if inv.status != InvoiceStatus.draft:
        raise HTTPException(409, "Invoice is not a draft")
    if not inv.lines:
        raise HTTPException(422, "Invoice has no lines")
    inv.status = InvoiceStatus.approved
    inv.approved_by, inv.approved_at = user.id, datetime.now(timezone.utc)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="approve",
                 entity="invoice", entity_id=inv.id)
    db.commit()
    return to_out(db, inv)


@router.post("/invoices/{invoice_id}/void", response_model=InvoiceOut)
def void(invoice_id: str, user: BillingStaff, db: DB):
    inv = _inv(db, user.practice_id, invoice_id)
    if paid_cents(inv) > 0:
        raise HTTPException(409, "Invoice has payments. Issue a credit note instead.")
    inv.status = InvoiceStatus.void
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="void",
                 entity="invoice", entity_id=inv.id)
    db.commit()
    return to_out(db, inv)


@router.post("/invoices/{invoice_id}/payments", response_model=InvoiceOut)
def record_payment(invoice_id: str, body: PaymentIn, user: Cashier, db: DB):
    inv = _inv(db, user.practice_id, invoice_id)
    if inv.status != InvoiceStatus.approved:
        raise HTTPException(409, "Approve the invoice before taking payment")
    try:
        method = PaymentMethod(body.method)
    except ValueError:
        raise HTTPException(422, "Unknown payment method")
    # Protects against duplicate payments (spec section 10).
    if body.amount_cents > total_cents(inv) - paid_cents(inv):
        raise HTTPException(409, "Payment is more than the outstanding balance")
    if body.reference and any(p.reference == body.reference and p.method == method
                              for p in inv.payments):
        raise HTTPException(409, "A payment with this reference was already recorded")
    inv.payments.append(Payment(practice_id=user.practice_id, amount_cents=body.amount_cents,
                                method=method, reference=body.reference, received_by=user.id))
    if method == PaymentMethod.medical_aid:
        inv.claim_status = "paid" if paid_cents(inv) >= total_cents(inv) \
            else "partially_paid"
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="payment",
                 entity="invoice", entity_id=inv.id,
                 detail={"amount_cents": body.amount_cents, "method": method.value})
    db.commit()
    db.refresh(inv)
    return to_out(db, inv)


class ClaimStatusIn(BaseModel):
    claim_status: Literal["submitted", "accepted", "rejected", "not_submitted"]
    note: str | None = None


@router.post("/invoices/{invoice_id}/claim-status", response_model=InvoiceOut)
def set_claim_status(invoice_id: str, body: ClaimStatusIn, user: BillingStaff, db: DB):
    """Manual claim tracking until a claims switch (Phase 2) reports it automatically."""
    inv = _inv(db, user.practice_id, invoice_id)
    if inv.status != InvoiceStatus.approved:
        raise HTTPException(409, "Only approved invoices can be claimed")
    inv.claim_status = body.claim_status
    inv.claim_note = (body.note or "").strip()[:300] or None
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="claim_status",
                 entity="invoice", entity_id=inv.id, detail=body.model_dump())
    db.commit()
    return to_out(db, inv)


# --- reports --------------------------------------------------------------
@router.get("/reports/cash-up", response_model=CashUpOut)
def cash_up(user: Cashier, db: DB, day: date | None = None):
    """Daily cash-up: money received today by method."""
    if day is None:  # "today" in the practice's time zone, not UTC
        day = datetime.now(ZoneInfo(get_settings().practice_timezone)).date()
    start, end = day_bounds(datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
                            + timedelta(hours=12))
    pays = db.scalars(select(Payment).where(Payment.practice_id == user.practice_id,
                                            Payment.received_at >= start,
                                            Payment.received_at <= end)).all()
    by_method: dict[str, int] = {}
    for p in pays:
        by_method[p.method.value] = by_method.get(p.method.value, 0) + p.amount_cents
    approved = db.scalars(select(Invoice).where(Invoice.practice_id == user.practice_id,
                                                Invoice.approved_at >= start,
                                                Invoice.approved_at <= end)).all()
    return CashUpOut(date=day, by_method=by_method, total_cents=sum(by_method.values()),
                     payments=len(pays), invoices_approved=len(approved),
                     billed_cents=sum(total_cents(i) for i in approved))


@router.get("/reports/aged-debt", response_model=AgedDebtOut)
def aged_debt(user: BillingStaff, db: DB):
    now = datetime.now(timezone.utc)
    buckets = {"current": 0, "days_30": 0, "days_60": 0, "days_90_plus": 0}
    for inv in db.scalars(select(Invoice).where(Invoice.practice_id == user.practice_id,
                                                Invoice.status == InvoiceStatus.approved)):
        bal = total_cents(inv) - paid_cents(inv)
        if bal <= 0:
            continue
        at = inv.approved_at or inv.created_at
        age = (now - (at if at.tzinfo else at.replace(tzinfo=timezone.utc))).days
        key = ("current" if age < 30 else "days_30" if age < 60
               else "days_60" if age < 90 else "days_90_plus")
        buckets[key] += bal
    return AgedDebtOut(**buckets, total=sum(buckets.values()))
