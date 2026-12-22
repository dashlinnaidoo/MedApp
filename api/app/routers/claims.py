"""The claims centre, benefit checks and receipts. The rules are in ``app.claims``."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import audit, claims, readiness
from ..billing import aid_paid_cents, receipt, service_date, total_cents
from ..claim_schemas import (
    BenefitCheckIn,
    BenefitCheckOut,
    ClaimAnswerIn,
    ClaimDetailOut,
    ClaimEventOut,
    ClaimLineOut,
    ClaimOptionsOut,
    ClaimOut,
    ClaimPlanIn,
    ClaimSentIn,
    ClaimSettleIn,
    ClaimSummaryOut,
    CountOut,
    ProblemOut,
    ReceiptOut,
    RejectionOut,
    RemittanceIn,
    SchemeRuleIn,
    SchemeRuleOut,
)
from ..db import get_db
from ..models import (
    Appointment,
    BenefitCheck,
    Claim,
    ClaimEvent,
    Consultation,
    Invoice,
    Patient,
    Payment,
    SchemeRule,
    StaffUser,
)
from .billing import BillingStaff, Cashier, _inv
from .patients import get_patient

router = APIRouter(tags=["claims"])
DB = Annotated[Session, Depends(get_db)]
Which = Literal[
    "attention",
    "to_send",
    "waiting",
    "accepted",
    "rejected",
    "finished",
    "ready",
    "needs_correction",
    "submitted",
    "pending",
    "part_paid",
    "paid",
    "closed",
]


@contextmanager
def _saving(db: Session) -> Iterator[None]:
    """Save everything, or nothing if a rule refused it."""
    try:
        yield
        db.commit()
    except HTTPException:
        db.rollback()
        raise


def _claim(db: Session, user: StaffUser, claim_id: str) -> Claim:
    c = db.scalar(select(Claim).where(Claim.id == claim_id, Claim.practice_id == user.practice_id))
    if c is None:
        raise HTTPException(404, "Claim not found")
    return c


def _fields(db: Session, c: Claim, inv: Invoice, problems: list[claims.Problem]) -> dict:
    p = db.get(Patient, c.patient_id)
    owner = db.get(StaffUser, c.owner_id) if c.owner_id else None
    return {
        "id": c.id,
        "invoice_id": inv.id,
        "invoice_number": inv.number,
        "patient_id": p.id,
        "patient_name": f"{p.first_name} {p.last_name}",
        "scheme": c.scheme,
        "member_number": c.member_number,
        "status": c.status,
        "service_date": service_date(db, inv),
        "claim_deadline": claims.deadline(db, inv),
        "claimed_cents": c.claimed_cents,
        "approved_cents": c.approved_cents,
        "scheme_paid_cents": aid_paid_cents(inv),
        "outstanding_cents": claims.outstanding_cents(c, inv),
        "submitted_at": c.submitted_at,
        "submitted_via": c.submitted_via,
        "scheme_reference": c.scheme_reference,
        "rejection_category": c.rejection_category,
        "rejection_label": claims.REJECTIONS[c.rejection_category][0] if c.rejection_category else "",
        "rejection_reason": c.rejection_reason,
        "follow_up_on": c.follow_up_on,
        "owner_id": c.owner_id,
        "owner_name": owner.full_name if owner else "",
        "attempt": c.attempt,
        "attention": claims.attention(db, c, inv),
        "next_step": claims.next_step(c, problems),
    }


def _detail(db: Session, c: Claim) -> ClaimDetailOut:
    inv = db.get(Invoice, c.invoice_id)
    problems = claims.refresh(db, c, inv)
    visit = db.get(Consultation, inv.consultation_id) if inv.consultation_id else None
    rule = claims.scheme_rule(db, c.practice_id, c.scheme)
    check = claims.latest_benefit_check(db, c.patient_id)
    events = db.scalars(select(ClaimEvent).where(ClaimEvent.claim_id == c.id).order_by(ClaimEvent.id))
    return ClaimDetailOut(
        **_fields(db, c, inv, problems),
        doctor_name=visit.practitioner_name if visit else "",
        dependant_code=db.get(Patient, c.patient_id).dependant_code,
        invoice_status=inv.status.value,
        icd10_codes=inv.icd10_codes or [],
        lines=[ClaimLineOut.model_validate(x) for x in inv.lines],
        invoice_total_cents=total_cents(inv),
        advice=claims.REJECTIONS[c.rejection_category][1] if c.rejection_category else "",
        problems=[ProblemOut.model_validate(p) for p in problems],
        events=[ClaimEventOut.model_validate(e) for e in events],
        how_to_claim=rule.how_to_claim if rule else "",
        benefit_check=BenefitCheckOut.model_validate(check) if check else None,
    )


# --- the claims centre ------------------------------------------------------


def _rows(db: Session, user: StaffUser, *where) -> list[tuple[Claim, Invoice]]:
    # The patients and visits are read in one go; the session then has them at hand.
    rows = db.execute(
        select(Claim, Invoice, Patient, Consultation)
        .join(Invoice, Invoice.id == Claim.invoice_id)
        .join(Patient, Patient.id == Claim.patient_id)
        .outerjoin(Consultation, Consultation.id == Invoice.consultation_id)
        .where(Claim.practice_id == user.practice_id, *where)
        .options(selectinload(Invoice.lines), selectinload(Invoice.payments))
        .order_by(Claim.updated_at.desc(), Claim.id)
    ).all()
    return [(c, inv) for c, inv, _, _ in rows]


def _open_claims(db: Session, user: StaffUser) -> dict[str, list[claims.Problem]]:
    """Every invoice that should be claimed has its claim, with fresh checks."""
    with _saving(db):
        claims.sync(db, user.practice_id)
        return claims.refresh_unsent(db, user.practice_id)


@router.get("/claims", response_model=list[ClaimOut])
def list_claims(user: Cashier, db: DB, status: Which | None = None, mine: bool = False, q: str = ""):
    """Without a status: every claim that isn't finished. The one that is due first comes first."""
    problems = _open_claims(db, user)
    where = [Claim.owner_id == user.id] if mine else []
    finished = claims.GROUPS["finished"]
    if status in (None, "attention"):
        where.append(Claim.status.not_in(finished))
    else:
        where.append(Claim.status.in_(claims.GROUPS.get(status, (status,))))
    out = [ClaimOut(**_fields(db, c, inv, problems.get(c.id, []))) for c, inv in _rows(db, user, *where)]
    if status == "attention":
        out = [c for c in out if c.attention]
    if words := q.lower().split():
        out = [
            c
            for c in out
            if all(
                w
                in " ".join(
                    (c.patient_name, c.invoice_number, c.scheme, c.member_number, c.scheme_reference or "")
                ).lower()
                for w in words
            )
        ]
    if status in (*finished, "finished"):
        return out[:200]
    return sorted(out, key=lambda c: (not c.attention, c.follow_up_on or c.claim_deadline, c.invoice_number))


@router.get("/claims/summary", response_model=ClaimSummaryOut)
def summary(user: Cashier, db: DB):
    _open_claims(db, user)
    totals = {g: CountOut(count=0, cents=0) for g in ("to_send", "waiting", "accepted", "rejected")}
    needs = 0
    for c, inv in _rows(db, user, Claim.status.not_in(claims.GROUPS["finished"])):
        group = totals[next(g for g in totals if c.status in claims.GROUPS[g])]
        group.count += 1
        group.cents += claims.outstanding_cents(c, inv)
        needs += bool(claims.attention(db, c, inv))
    return ClaimSummaryOut(attention=needs, **totals)


@router.get("/claims/options", response_model=ClaimOptionsOut)
def options(user: Cashier):
    return ClaimOptionsOut(
        rejections=[
            RejectionOut(value=k, label=label, advice=advice)
            for k, (label, advice) in claims.REJECTIONS.items()
        ]
    )


@router.post("/claims/remittance", response_model=list[ClaimOut])
def enter_scheme_payment(body: RemittanceIn, user: BillingStaff, db: DB):
    """One payment from a scheme for one or more claims. All of it is recorded, or none."""
    with _saving(db):
        done = claims.remittance(
            db,
            user,
            scheme=body.scheme,
            reference=body.reference,
            paid_on=body.paid_on,
            items=[(i.claim_id, i.paid_cents, i.note) for i in body.items],
        )
    order = {i.claim_id: n for n, i in enumerate(body.items)}
    return [
        ClaimOut(**_fields(db, c, db.get(Invoice, c.invoice_id), []))
        for c in sorted(done, key=lambda c: order[c.id])
    ]


@router.get("/claims/{claim_id}", response_model=ClaimDetailOut)
def get_claim(claim_id: str, user: Cashier, db: DB):
    with _saving(db):
        return _detail(db, _claim(db, user, claim_id))


@router.get("/invoices/{invoice_id}/claim", response_model=ClaimDetailOut)
def claim_of_invoice(invoice_id: str, user: Cashier, db: DB):
    """The claim for an invoice, made now if it is an older invoice without one."""
    inv = _inv(db, user.practice_id, invoice_id)
    with _saving(db):
        return _detail(db, claims.ensure_claim(db, inv))


@router.patch("/claims/{claim_id}", response_model=ClaimDetailOut)
def plan(claim_id: str, body: ClaimPlanIn, user: BillingStaff, db: DB):
    c = _claim(db, user, claim_id)
    with _saving(db):
        claims.change_plan(db, c, user, body.model_dump(exclude_unset=True))
        return _detail(db, c)


@router.post("/claims/{claim_id}/sent", response_model=ClaimDetailOut)
def mark_as_sent(claim_id: str, body: ClaimSentIn, user: Cashier, db: DB):
    """Staff sent this claim to the scheme themselves."""
    c = _claim(db, user, claim_id)
    with _saving(db):
        claims.mark_sent(db, c, user, **body.model_dump())
        return _detail(db, c)


@router.post("/claims/{claim_id}/response", response_model=ClaimDetailOut)
def scheme_answered(claim_id: str, body: ClaimAnswerIn, user: BillingStaff, db: DB):
    c = _claim(db, user, claim_id)
    with _saving(db):
        claims.record_response(db, c, user, **body.model_dump())
        return _detail(db, c)


@router.post("/claims/{claim_id}/settle", response_model=ClaimDetailOut)
def settle(claim_id: str, body: ClaimSettleIn, user: BillingStaff, db: DB):
    """What happens to the part the scheme didn't pay."""
    c = _claim(db, user, claim_id)
    with _saving(db):
        claims.settle(db, c, user, outcome=body.outcome, note=body.note)
        return _detail(db, c)


@router.put("/scheme-rules/claiming", response_model=SchemeRuleOut)
def save_scheme_rule(body: SchemeRuleIn, user: BillingStaff, db: DB):
    """How this practice claims from a scheme. Staff see it beside the claim."""
    scheme = body.scheme.strip()
    rule = claims.scheme_rule(db, user.practice_id, scheme)
    if rule is None:
        rule = SchemeRule(
            practice_id=user.practice_id, scheme=scheme, required_documents=[], authorisation_note=""
        )
        db.add(rule)
    rule.how_to_claim = body.how_to_claim.strip()
    db.flush()
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="update",
        entity="scheme_rule",
        entity_id=rule.id,
        detail={"scheme": scheme},
    )
    db.commit()
    return rule


# --- benefit checks ------------------------------------------------------------


@router.get("/patients/{patient_id}/benefit-checks", response_model=list[BenefitCheckOut])
def benefit_checks(patient_id: str, user: Cashier, db: DB):
    """What the scheme said about this patient's cover, newest first."""
    p = get_patient(db, user.practice_id, patient_id)
    return db.scalars(
        select(BenefitCheck)
        .where(BenefitCheck.patient_id == p.id)
        .order_by(BenefitCheck.checked_at.desc(), BenefitCheck.id)
        .limit(20)
    ).all()


@router.post("/patients/{patient_id}/benefit-checks", response_model=BenefitCheckOut, status_code=201)
def record_benefit_check(patient_id: str, body: BenefitCheckIn, user: Cashier, db: DB):
    p = get_patient(db, user.practice_id, patient_id)
    if body.appointment_id:
        a = db.get(Appointment, body.appointment_id)
        if a is None or a.practice_id != user.practice_id or a.patient_id != p.id:
            raise HTTPException(404, "Appointment not found")
    with _saving(db):
        check = claims.record_benefit_check(db, p, user, **body.model_dump())
        db.flush()
        # The check may be what a coming visit was waiting for.
        readiness.refresh_patient(db, p, user.id)
        return check


# --- receipts ---------------------------------------------------------------------


@router.get("/payments/{payment_id}/receipt", response_model=ReceiptOut)
def payment_receipt(payment_id: str, user: Cashier, db: DB):
    x = db.get(Payment, payment_id)
    if x is None or x.practice_id != user.practice_id:
        raise HTTPException(404, "Payment not found")
    return receipt(db, x)
