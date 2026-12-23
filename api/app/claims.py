"""Medical aid claims, which each practice sends to the schemes itself.

MediFlow never sends anything to a scheme. Staff do, and then record here what
they sent, what the scheme answered and what it paid. This module owns the
steps a claim can take, the checks before it is sent, and the tasks that make
sure nobody forgets one. ``Invoice.claim_status`` mirrors the claim's status.

    ready / needs_correction / rejected -> submitted
    submitted -> pending, accepted, rejected       pending -> accepted, rejected
    accepted -> rejected (schemes do change their minds)
    submitted / pending / accepted / part_paid -> part_paid, paid   (by payment)
    part_paid -> submitted (dispute)     rejected / part_paid -> closed

Nothing here commits, so a claim is saved together with what caused the change.
Every change first locks the invoice, so two people can't both make it.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session, selectinload

from . import audit, icd10
from .after_commit import after_commit
from .billing import (
    account_holder,
    add_months,
    aid_paid_cents,
    awaiting_medical_aid,
    estimate_medical_aid,
    paid_cents,
    service_date,
    total_cents,
)
from .config import get_settings
from .models import (
    BenefitCheck,
    Claim,
    ClaimEvent,
    Consultation,
    ConsultationStatus,
    Invoice,
    InvoiceStatus,
    Patient,
    Payment,
    PaymentMethod,
    Practice,
    SchemeRule,
    StaffUser,
    Tariff,
    Task,
)
from .realtime import hub
from .services import day_bounds
from .tasks import KINDS, OPEN, actor_name, close_tasks, open_task

STATUSES = (
    "ready",
    "needs_correction",
    "submitted",
    "pending",
    "accepted",
    "rejected",
    "part_paid",
    "paid",
    "closed",
)
UNSENT = ("ready", "needs_correction")
WAITING = ("submitted", "pending", "accepted")
# The lists on the claims page.
GROUPS = {
    "to_send": UNSENT,
    "waiting": ("submitted", "pending"),
    "accepted": ("accepted",),
    "rejected": ("rejected", "part_paid"),
    "finished": ("paid", "closed"),
}
# What each answer from the scheme may follow on.
ANSWERS = {
    "pending": ("submitted",),
    "accepted": ("submitted", "pending"),
    "rejected": ("submitted", "pending", "accepted"),
}
# Invoice.claim_status for each claim status, and back for invoices from before claims had their own record.
MIRROR = {"ready": "not_submitted", "needs_correction": "not_submitted", "part_paid": "partially_paid"}
FROM_INVOICE = {"not_submitted": "ready", "partially_paid": "part_paid"}
LABELS = {
    "ready": "ready to send",
    "needs_correction": "not ready to send",
    "submitted": "sent",
    "pending": "with the scheme",
    "accepted": "accepted",
    "rejected": "rejected",
    "part_paid": "paid short",
    "paid": "paid",
    "closed": "closed",
}
SENT_VIA = {
    "website": "The scheme's website",
    "software": "Other claims software",
    "email": "Email",
    "phone": "Phone",
    "paper": "Paper, by hand or post",
    "other": "Another way",
}
FOLLOW_UP_DAYS = 14
DEADLINE_DAYS = 30
# A task somebody finished by hand comes back after this long if the claim still hasn't moved.
QUIET = timedelta(days=7)

# Why schemes refuse, and what to do about it. The advice never suggests
# changing what the doctor recorded.
REJECTIONS: dict[str, tuple[str, str]] = {
    "membership": (
        "Membership not active",
        "Ask the scheme from when, tell the patient, and bill the patient if it is right.",
    ),
    "benefits_exhausted": (
        "Benefits used up",
        "Confirm it with the scheme, then bill the patient or write it off.",
    ),
    "member_details": (
        "Member details don't match",
        "Compare the details with the card, correct them and send the claim again.",
    ),
    "dependant_code": (
        "Wrong dependant code",
        "Check the code on the card, correct it on the patient's page and send the claim again.",
    ),
    "diagnosis_code": (
        "Diagnosis code not accepted",
        "Ask the doctor to check the code. Never change it just to get the claim paid.",
    ),
    "price": (
        "Procedure code or price not accepted",
        "Ask the scheme which line and why, then send the claim again or settle the difference.",
    ),
    "authorisation": (
        "Authorisation needed",
        "Get the authorisation number from the scheme and send the claim again with it.",
    ),
    "documents": (
        "Documents missing",
        "Send the documents the scheme asked for, then record the claim as sent again.",
    ),
    "duplicate": (
        "Duplicate claim",
        "Find the first claim. If this one is the copy, close it. If not, show the scheme they differ.",
    ),
    "late": (
        "Sent too late",
        "Ask the scheme to accept it with proof of the first date sent, or write it off.",
    ),
    "other": ("Another reason", "Phone the scheme, find out what they need and send the claim again."),
}


@dataclass(frozen=True)
class Problem:
    code: str
    message: str
    # The staff website page where it is put right.
    fix_link: str | None
    blocking: bool = True


@dataclass(frozen=True)
class Estimate:
    aid_cents: int
    # None: nobody knows until the benefits are checked.
    patient_cents: int | None
    # checked, not_checked, private or inactive
    basis: str


def local_day(now: datetime | None = None) -> date:
    """Today at the practice."""
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(get_settings().practice_timezone)).date()


def _at_noon(day: date) -> datetime:
    """A moment on a day staff typed in. Today is now, so the order of events stays right."""
    if day == local_day():
        return datetime.now(timezone.utc)
    return datetime.combine(day, time(12), tzinfo=ZoneInfo(get_settings().practice_timezone)).astimezone(
        timezone.utc
    )


def _money(cents: int) -> str:
    return f"R {cents / 100:,.2f}"


def deadline(db: Session, inv: Invoice) -> date:
    return add_months(service_date(db, inv), 4)


# --- benefits ---------------------------------------------------------------


def member(db: Session, patient: Patient) -> Patient:
    """Whose card the claim is for: the patient's own, or the main member's."""
    holder = account_holder(db, patient)
    own = patient.medical_aid_scheme and patient.medical_aid_number
    return patient if own and patient.medical_aid_number != holder.medical_aid_number else holder


def latest_benefit_check(db: Session, patient_id: str) -> BenefitCheck | None:
    """The newest check for exactly this patient. Family members have their own benefits."""
    return db.scalar(
        select(BenefitCheck)
        .where(BenefitCheck.patient_id == patient_id)
        .order_by(BenefitCheck.checked_at.desc(), BenefitCheck.id)
        .limit(1)
    )


def _not_active(db: Session, patient: Patient) -> BenefitCheck | None:
    """The check that says this membership has stopped. A main member's counts for the family."""
    own = latest_benefit_check(db, patient.id)
    b = own or latest_benefit_check(db, member(db, patient).id)
    return b if b is not None and b.membership_status in ("ended", "suspended") else None


def estimate(db: Session, patient: Patient, amount_cents: int) -> Estimate:
    """How an amount splits between the medical aid and the patient, from what
    the scheme said. Before anyone has asked the scheme, nobody knows."""
    if not (patient.medical_aid_number or account_holder(db, patient).medical_aid_number):
        return Estimate(0, amount_cents, "private")
    if _not_active(db, patient):
        return Estimate(0, amount_cents, "inactive")
    b = latest_benefit_check(db, patient.id)
    expired = b is not None and b.valid_until is not None and b.valid_until < local_day()
    if b is None or b.membership_status != "active" or b.covers_cents is None or expired:
        return Estimate(0, None, "not_checked")
    aid = max(0, min(b.covers_cents, amount_cents) - (b.copay_cents or 0))
    return Estimate(aid, amount_cents - aid, "checked")


def split_basis(db: Session, inv: Invoice) -> str:
    """Whether the split on an invoice is an estimate from a benefit check, or
    simply everything that will be claimed. Screens word it differently."""
    if not inv.medical_aid_estimate_cents:
        return "private"
    if inv.medical_aid_estimate_cents < total_cents(inv):
        return "checked"
    e = estimate(db, db.get(Patient, inv.patient_id), total_cents(inv))
    return "checked" if e.basis == "checked" and e.aid_cents == total_cents(inv) else "not_checked"


def record_benefit_check(
    db: Session, patient: Patient, user: StaffUser, *, card_matches: bool, **values
) -> BenefitCheck:
    from .services import reserve_patient

    reserve_patient(db, patient.id)
    last = latest_benefit_check(db, patient.id)
    if (
        last
        and last.checked_by_name == user.full_name
        and last.checked_at > datetime.now(timezone.utc) - timedelta(minutes=2)
        and all(getattr(last, k) == v for k, v in values.items())
    ):
        b = last  # a double tap
    else:
        b = BenefitCheck(
            practice_id=patient.practice_id, patient_id=patient.id, checked_by_name=user.full_name, **values
        )
        db.add(b)
        db.flush()
        audit.record(
            db,
            practice_id=patient.practice_id,
            actor=user.id,
            action="benefit_check",
            entity="patient",
            entity_id=patient.id,
            detail={"membership": b.membership_status},
        )
    if b.membership_status == "active" and card_matches and b.valid_until:
        patient.medical_aid_valid_until = b.valid_until
    # Bills that weren't claimed yet get the new split.
    for inv in db.scalars(
        select(Invoice).where(
            Invoice.practice_id == patient.practice_id,
            Invoice.patient_id == patient.id,
            Invoice.status != InvoiceStatus.void,
            Invoice.claim_status == "not_submitted",
            Invoice.medical_aid_estimate_cents > 0,
        )
    ).all():
        _lock(db, inv)
        if inv.claim_status != "not_submitted":
            continue  # somebody sent it just now
        e = estimate(db, patient, total_cents(inv))
        if e.basis == "checked" and e.aid_cents:
            inv.medical_aid_estimate_cents = e.aid_cents
    _announce(db, patient.practice_id)
    return b


# --- the claim's record -------------------------------------------------------


def _announce(db: Session, practice_id: str) -> None:
    after_commit(
        db, lambda: hub.notify(practice_id, {"type": "claims.changed"}), once=f"claims:{practice_id}"
    )


def _lock(db: Session, inv: Invoice, claim: Claim | None = None) -> None:
    """Make everyone who is changing this invoice or its claim wait their turn,
    then read what the last one saved."""
    db.flush()
    db.execute(
        update(Invoice)
        .where(Invoice.id == inv.id)
        .values(number=Invoice.number)
        .execution_options(synchronize_session=False)
    )
    db.expire(inv)
    if claim is not None:
        db.refresh(claim)


def _event(
    db: Session,
    claim: Claim,
    event: str,
    actor: str,
    *,
    reference: str | None = None,
    amount_cents: int | None = None,
    note: str = "",
) -> None:
    claim.updated_at = datetime.now(timezone.utc)
    db.add(
        ClaimEvent(
            practice_id=claim.practice_id,
            claim_id=claim.id,
            event=event,
            status=claim.status,
            reference=reference,
            amount_cents=amount_cents,
            note=note,
            actor=actor,
            actor_name=actor_name(db, actor),
        )
    )
    audit.record(
        db,
        practice_id=claim.practice_id,
        actor=actor,
        action=event,
        entity="claim",
        entity_id=claim.id,
        detail={"status": claim.status, "attempt": claim.attempt},
    )
    db.flush()
    _announce(db, claim.practice_id)


def _mirror(claim: Claim, inv: Invoice, note: str | None = None) -> None:
    never_sent = claim.status == "closed" and claim.attempt == 0
    inv.claim_status = "not_submitted" if never_sent else MIRROR.get(claim.status, claim.status)
    inv.claim_note = (note or "")[:300] or None


def _details(db: Session, claim: Claim, inv: Invoice) -> None:
    """Until a claim is sent it follows the patient's card and the invoice."""
    who = member(db, db.get(Patient, inv.patient_id))
    total = total_cents(inv)
    fresh = {
        "scheme": who.medical_aid_scheme or "",
        "member_number": who.medical_aid_number or "",
        "claimed_cents": min(inv.medical_aid_estimate_cents or total, total),
    }
    for k, v in fresh.items():
        if getattr(claim, k) != v:
            setattr(claim, k, v)


def claim_for(db: Session, inv: Invoice) -> Claim | None:
    return db.scalar(select(Claim).where(Claim.invoice_id == inv.id))


def ensure_claim(db: Session, inv: Invoice) -> Claim:
    """The invoice's claim. An invoice from before claims had their own record
    gets one now, at the step its old status says."""
    claim = claim_for(db, inv)
    if claim is not None:
        return claim
    patient = db.get(Patient, inv.patient_id)
    who = member(db, patient)
    if not (who.medical_aid_scheme or who.medical_aid_number):
        raise HTTPException(422, "This patient has no medical aid on file. Bill the patient instead.")
    _lock(db, inv)
    dialect = {"sqlite": sqlite, "postgresql": postgresql}[db.get_bind().dialect.name]
    status = FROM_INVOICE.get(inv.claim_status, inv.claim_status)
    now = datetime.now(timezone.utc)
    new_id = db.scalar(
        dialect.insert(Claim)
        .values(
            id=str(uuid.uuid4()),
            practice_id=inv.practice_id,
            invoice_id=inv.id,
            patient_id=inv.patient_id,
            scheme="",
            member_number="",
            status=status,
            claimed_cents=0,
            attempt=0 if status == "ready" else 1,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=[Claim.invoice_id])
        .returning(Claim.id)
    )
    claim = claim_for(db, inv)
    if new_id is None:
        return claim  # somebody else just made it
    _details(db, claim, inv)
    if status != "ready":
        if status in WAITING:
            claim.follow_up_on = local_day() + timedelta(days=FOLLOW_UP_DAYS)
        if status == "rejected":
            claim.rejection_category, claim.rejection_reason = "other", inv.claim_note
        _event(
            db,
            claim,
            "imported",
            "system",
            note=" ".join(x for x in ("Recorded before claims had their own history.", inv.claim_note) if x),
        )
        if status == "rejected":
            _open_fix(db, claim, inv, REJECTIONS["other"][1])
        elif status == "part_paid":
            _open_short(db, claim, inv)
    db.flush()
    return claim


def forget(db: Session, inv: Invoice) -> None:
    """The draft invoice is about to be deleted (the visit turned out to be no charge)."""
    claim = claim_for(db, inv)
    if claim is not None:
        _end_tasks(db, claim, "The visit isn't charged", "system")
        db.query(ClaimEvent).filter_by(claim_id=claim.id).delete(synchronize_session=False)
        db.delete(claim)
    db.execute(
        update(Task)
        .where(Task.invoice_id == inv.id)
        .values(invoice_id=None)
        .execution_options(synchronize_session=False)
    )
    db.flush()


# --- tasks ----------------------------------------------------------------------


def _key(claim: Claim, what: str) -> str:
    return f"claim_{what}:{claim.id}"


def _end_tasks(db: Session, claim: Claim, outcome: str, actor: str) -> None:
    for what in ("fix", "chase", "deadline", "short"):
        close_tasks(db, claim.practice_id, _key(claim, what), outcome=outcome, actor=actor)


def _open(db: Session, claim: Claim, inv: Invoice, what: str, kind: str, title: str, **kw) -> None:
    p = db.get(Patient, inv.patient_id)
    c = db.get(Consultation, inv.consultation_id) if inv.consultation_id else None
    open_task(
        db,
        claim.practice_id,
        kind,
        f"{title} {p.first_name} {p.last_name} ({inv.number})",
        role=KINDS[kind].role,
        dedupe_key=_key(claim, what),
        assigned_to_id=claim.owner_id,
        patient_id=inv.patient_id,
        invoice_id=inv.id,
        appointment_id=c.appointment_id if c else None,
        related=("claim", claim.id),
        link=f"/claims?claim={claim.id}",
        **kw,
    )


def _in_two_days(now: datetime | None = None) -> datetime:
    return (now or datetime.now(timezone.utc)) + timedelta(days=2)


def _open_fix(db: Session, claim: Claim, inv: Invoice, advice: str) -> None:
    _open(
        db,
        claim,
        inv,
        "fix",
        "correct_claim",
        "Sort out the rejected claim for",
        priority="high",
        due_at=_in_two_days(),
        completion=advice[:300],
        detail=claim.rejection_reason or "",
    )


def _open_short(db: Session, claim: Claim, inv: Invoice) -> None:
    _open(
        db,
        claim,
        inv,
        "short",
        "short_payment",
        "Decide what happens to the unpaid part of the claim for",
        priority="high",
        due_at=_in_two_days(),
    )


def _is_open(db: Session, claim: Claim, what: str) -> bool:
    return (
        db.scalar(
            select(Task.id).where(
                Task.practice_id == claim.practice_id,
                Task.dedupe_key == _key(claim, what),
                Task.status.in_(OPEN),
            )
        )
        is not None
    )


def _dealt_with(db: Session, claim: Claim, what: str, now: datetime, due_at: datetime | None = None) -> bool:
    """Somebody said this task isn't needed, or finished it by hand a few days ago."""
    stmt = select(Task.id).where(
        Task.practice_id == claim.practice_id,
        Task.dedupe_key == _key(claim, what),
        or_(
            Task.status == "cancelled",
            and_(Task.status == "done", Task.completed_by != "system", Task.completed_at > now - QUIET),
        ),
    )
    if due_at is not None:
        stmt = stmt.where(Task.due_at == due_at)
    return db.scalar(stmt.limit(1)) is not None


# --- checks before sending ---------------------------------------------------------


def check(db: Session, claim: Claim) -> list[Problem]:
    """What would make the scheme refuse this claim. Blocking problems must be
    put right first. The others are warnings for staff to look at."""
    inv = db.get(Invoice, claim.invoice_id)
    patient = db.get(Patient, inv.patient_id)
    who = member(db, patient)
    c = db.get(Consultation, inv.consultation_id) if inv.consultation_id else None
    practice = db.get(Practice, inv.practice_id)
    card, visit = (
        f"/patients/{who.id}#medical-aid",
        f"/consult/{c.appointment_id}" if c and c.appointment_id else None,
    )
    out: list[Problem] = []

    def stop(code: str, message: str, link: str | None) -> None:
        out.append(Problem(code, message, link))

    def warn(code: str, message: str, link: str | None) -> None:
        out.append(Problem(code, message, link, blocking=False))

    if not who.medical_aid_scheme:
        stop("no_scheme", "Add the name of the medical aid to the patient's details.", card)
    if not who.medical_aid_number:
        stop("no_member_number", "Add the member number to the patient's details.", card)
    if who.medical_aid_verified_at is None:
        stop(
            "not_verified",
            "Check the medical aid details against the card first (Verify on the patient's page).",
            card,
        )
    if (patient.guardian_patient_id or patient.main_member_name) and not patient.dependant_code:
        stop(
            "no_dependant_code",
            "Add the dependant code from the card.",
            f"/patients/{patient.id}#medical-aid",
        )
    unknown = [code for code in inv.icd10_codes or [] if not icd10.is_valid(code)]
    if not inv.icd10_codes:
        stop(
            "no_icd10", "Medical aid claims need an ICD-10 code. Ask the doctor to add the diagnosis.", visit
        )
    elif unknown:
        stop(
            "unknown_icd10",
            f"ICD-10 code {', '.join(unknown)} isn't in the list. Ask the doctor to check it.",
            visit,
        )
    if not inv.lines:
        stop("no_lines", "Add the price list items first, from the procedures the doctor wrote.", "/billing")
    free = [line.code for line in inv.lines if line.unit_cents == 0]
    if free:
        stop(
            "zero_price",
            f"Item {', '.join(free)} has no price. Add it to the price list and the invoice.",
            "/billing",
        )
    if not (practice.bhf_practice_number or "").strip():
        stop("no_practice_number", "Add the practice number under Practice and staff.", "/staff")
    if c is not None and not (c.practitioner and (c.practitioner.hpcsa_number or "").strip()):
        name = c.practitioner_name or "the doctor"
        stop("no_hpcsa_number", f"Add {name}'s HPCSA number under Practice and staff.", "/staff")

    twin = _possible_duplicate(db, inv)
    if twin:
        warn(
            "duplicate",
            f"Invoice {twin} has the same item on the same day. Check this isn't billed twice.",
            "/billing",
        )
    prices = {
        t.code: t.amount_cents
        for t in db.scalars(select(Tariff).where(Tariff.practice_id == inv.practice_id))
    }
    other = [
        line.code
        for line in inv.lines
        if line.unit_cents and prices.get(line.code, line.unit_cents) != line.unit_cents
    ]
    if other:
        warn(
            "price_differs",
            f"The price of item {', '.join(other)} isn't the one on the price list.",
            "/billing",
        )
    last_day = deadline(db, inv)
    if last_day < local_day():
        warn(
            "past_deadline",
            f"The four months to claim ended on {last_day:%d %b %Y}. The scheme may refuse it.",
            None,
        )
    stopped = _not_active(db, patient)
    if stopped:
        warn(
            "membership",
            f"The membership was {stopped.membership_status} when benefits were last checked "
            f"({local_day(stopped.checked_at):%d %b %Y}).",
            card,
        )
    b = latest_benefit_check(db, patient.id)
    if b and b.authorisation_required and not (b.authorisation_number or "").strip():
        warn("authorisation", "The scheme wants an authorisation number, and none is recorded.", card)
    return out


def _possible_duplicate(db: Session, inv: Invoice) -> str | None:
    codes, day = {line.code for line in inv.lines}, service_date(db, inv)
    for x in db.scalars(
        select(Invoice).where(
            Invoice.practice_id == inv.practice_id,
            Invoice.patient_id == inv.patient_id,
            Invoice.id != inv.id,
            Invoice.status != InvoiceStatus.void,
        )
    ):
        if service_date(db, x) == day and codes & {line.code for line in x.lines}:
            return x.number
    return None


def _take_doctors_codes(db: Session, claim: Claim, inv: Invoice) -> None:
    """The doctor corrected the diagnosis on the visit after the invoice was
    approved. The claim carries what the doctor recorded, never anything else."""
    c = db.get(Consultation, inv.consultation_id) if inv.consultation_id else None
    if c is None or c.status != ConsultationStatus.signed:
        return
    codes = [d["code"] for d in c.diagnoses]
    if codes != (inv.icd10_codes or []):
        inv.icd10_codes = codes
        _event(db, claim, "codes_corrected", "system", note="The doctor changed the diagnosis on the visit.")


def still_busy(db: Session, inv: Invoice) -> bool:
    """On the day itself reception is still adding prices, so it's too early to call it a problem."""
    return inv.status == InvoiceStatus.draft and service_date(db, inv) >= local_day()


def refresh(db: Session, claim: Claim, inv: Invoice, now: datetime | None = None) -> list[Problem]:
    """Bring a claim that still has to be sent up to date with the patient, the
    visit and the invoice, and say what is wrong with it."""
    if claim.status not in (*UNSENT, "rejected"):
        return []
    now = now or datetime.now(timezone.utc)
    before = (claim.status, claim.scheme, claim.member_number, claim.claimed_cents)
    if inv.status != InvoiceStatus.void:
        c = db.get(Consultation, inv.consultation_id) if inv.consultation_id else None
        if c is not None and [d["code"] for d in c.diagnoses] != (inv.icd10_codes or []):
            _lock(db, inv, claim)
            if claim.status in (*UNSENT, "rejected"):
                _take_doctors_codes(db, claim, inv)
    problems = check(db, claim)
    if claim.status == "rejected":
        who = member(db, db.get(Patient, inv.patient_id))
        if (claim.scheme, claim.member_number) != (
            who.medical_aid_scheme or "",
            who.medical_aid_number or "",
        ):
            _lock(db, inv, claim)
            if claim.status == "rejected":
                _details(db, claim, inv)
        return problems
    blocking = [p for p in problems if p.blocking]
    paid_up = inv.status == InvoiceStatus.approved and total_cents(inv) <= paid_cents(inv)
    if inv.status == InvoiceStatus.void or paid_up:
        _lock(db, inv, claim)
        if claim.status in UNSENT:
            close(
                db,
                claim,
                inv,
                "system",
                "The invoice was voided" if not paid_up else "The account was paid in full",
            )
        return []
    who = member(db, db.get(Patient, inv.patient_id))
    total = total_cents(inv)
    wanted = (
        "needs_correction" if blocking else "ready",
        who.medical_aid_scheme or "",
        who.medical_aid_number or "",
        min(inv.medical_aid_estimate_cents or total, total),
    )
    if wanted != before:
        _lock(db, inv, claim)
        if claim.status not in UNSENT:
            return []  # somebody sent it just now
        claim.status = wanted[0]
        _details(db, claim, inv)
        claim.updated_at = now
        db.flush()
        _announce(db, claim.practice_id)
    if not blocking:
        close_tasks(db, claim.practice_id, _key(claim, "fix"), outcome="Nothing is wrong with it any more")
    elif not still_busy(db, inv) and deadline(db, inv) >= local_day(now):
        # Once it is open, only a new list of problems changes it.
        known = _is_open(db, claim, "fix")
        if known or not _dealt_with(db, claim, "fix", now):
            _open(
                db,
                claim,
                inv,
                "fix",
                "correct_claim",
                "Correct the claim for",
                due_at=None if known else _in_two_days(now),
                detail="\n".join(p.message for p in blocking),
                completion="The claim is corrected and sent.",
            )
    return problems


# --- the steps --------------------------------------------------------------------------


def _clean(text: str | None, most: int = 100) -> str | None:
    return (text or "").strip()[:most] or None


def _wrong_step(claim: Claim) -> HTTPException:
    return HTTPException(
        409,
        f"This claim is {LABELS[claim.status]}, so that can't be recorded now. Refresh to see what happened.",
    )


def _already_sent(db: Session, claim: Claim) -> HTTPException:
    last = db.scalar(
        select(ClaimEvent)
        .where(ClaimEvent.claim_id == claim.id, ClaimEvent.event == "sent")
        .order_by(ClaimEvent.id.desc())
        .limit(1)
    )
    who = f" by {last.actor_name} on {local_day(claim.submitted_at or last.at):%d %b %Y}" if last else ""
    return HTTPException(409, f"This claim was already marked as sent{who}.")


def mark_sent(
    db: Session,
    claim: Claim,
    user: StaffUser,
    *,
    via: str | None,
    reference: str | None,
    sent_on: date | None,
    confirm_warnings: bool = False,
) -> Claim:
    """Staff sent the claim to the scheme. Approves the invoice if it was a draft."""
    inv = db.get(Invoice, claim.invoice_id)
    _lock(db, inv, claim)
    if inv.status == InvoiceStatus.void:
        raise HTTPException(409, "This invoice was voided")
    if claim.status in WAITING:
        raise _already_sent(db, claim)
    if claim.status not in (*UNSENT, "rejected") and not (claim.status == "closed" and claim.attempt == 0):
        raise _wrong_step(claim)
    if inv.lines and total_cents(inv) and total_cents(inv) <= paid_cents(inv):
        raise HTTPException(409, "This invoice is already paid in full, so there is nothing to claim.")
    today, day = local_day(), sent_on or local_day()
    if day > today:
        raise HTTPException(422, "The date sent can't be in the future.")
    if day < service_date(db, inv):
        raise HTTPException(422, "The date sent can't be before the visit.")
    _take_doctors_codes(db, claim, inv)
    problems = check(db, claim)
    if blocking := [p.message for p in problems if p.blocking]:
        raise HTTPException(422, " ".join(blocking))
    if _patient_pays(db, inv):
        raise HTTPException(409, "The doctor marked this visit as patient pays, so it can't be claimed. "
                                 "If that is wrong, ask the doctor to change who the bill goes to.")
    if problems and not confirm_warnings:
        raise HTTPException(422, "Look at this first, then confirm: " + " ".join(p.message for p in problems))
    if inv.status == InvoiceStatus.draft:
        inv.status = InvoiceStatus.approved
        inv.approved_by, inv.approved_at = user.id, datetime.now(timezone.utc)
        audit.record(
            db,
            practice_id=inv.practice_id,
            actor=user.id,
            action="approve",
            entity="invoice",
            entity_id=inv.id,
        )
    if not inv.medical_aid_estimate_cents:
        inv.medical_aid_estimate_cents = total_cents(inv)
    _details(db, claim, inv)
    claim.status = "submitted"
    claim.attempt += 1
    claim.submitted_at, claim.submitted_via, claim.scheme_reference = _at_noon(day), via, _clean(reference)
    claim.responded_at = claim.approved_cents = claim.rejection_category = claim.rejection_reason = None
    claim.follow_up_on = max(day + timedelta(days=FOLLOW_UP_DAYS), today)
    _mirror(claim, inv, f"Marked as sent by {user.full_name} on {day:%d %b %Y}")
    how = SENT_VIA.get(via or "", "")
    _event(
        db,
        claim,
        "sent",
        user.id,
        reference=claim.scheme_reference,
        amount_cents=claim.claimed_cents,
        note=". ".join(
            x
            for x in (f"Sent on {day:%d %b %Y}", how, f"Attempt {claim.attempt}" if claim.attempt > 1 else "")
            if x
        ),
    )
    _end_tasks(db, claim, "The claim was sent", user.id)
    return claim


def record_response(
    db: Session,
    claim: Claim,
    user: StaffUser,
    *,
    status: str,
    reference: str | None = None,
    approved_cents: int | None = None,
    category: str | None = None,
    reason: str | None = None,
    note: str | None = None,
) -> Claim:
    """What the scheme answered."""
    inv = db.get(Invoice, claim.invoice_id)
    _lock(db, inv, claim)
    if claim.status not in ANSWERS[status]:
        raise _wrong_step(claim)
    reason, reference, note = _clean(reason, 300), _clean(reference), (note or "").strip()
    if status == "rejected":
        if category not in REJECTIONS:
            raise HTTPException(422, "Choose why the scheme rejected the claim.")
        if category == "other" and not reason:
            raise HTTPException(422, "Write down why the scheme rejected the claim.")
    if status == "accepted" and approved_cents is not None:
        if approved_cents == 0:
            raise HTTPException(422, "If the scheme will pay nothing, record the claim as rejected instead.")
        if approved_cents > total_cents(inv):
            raise HTTPException(422, "The approved amount is more than the invoice.")
    claim.status, claim.responded_at = status, datetime.now(timezone.utc)
    claim.scheme_reference = reference or claim.scheme_reference
    claim.approved_cents = approved_cents if status == "accepted" else None
    claim.follow_up_on = None if status == "rejected" else local_day() + timedelta(days=FOLLOW_UP_DAYS)
    if status == "rejected":
        claim.rejection_category, claim.rejection_reason = category, reason
        note = ". ".join(x.rstrip(".") for x in (REJECTIONS[category][0], reason, note) if x)
    _mirror(claim, inv, note)
    _event(db, claim, status, user.id, reference=reference, amount_cents=claim.approved_cents, note=note)
    _end_tasks(
        db,
        claim,
        f"The claim was {LABELS[status]}" if status != "pending" else "The scheme is still busy with it",
        user.id,
    )
    if status == "rejected":
        _open_fix(db, claim, inv, REJECTIONS[category][1])
    return claim


def close(db: Session, claim: Claim, inv: Invoice, actor: str, note: str) -> None:
    claim.status, claim.follow_up_on = "closed", None
    _mirror(claim, inv, note)
    _event(db, claim, "closed", actor, note=note)
    _end_tasks(db, claim, note, actor)


def invoice_voided(db: Session, inv: Invoice, user: StaffUser) -> None:
    claim = claim_for(db, inv)
    if claim is not None and claim.status != "closed":
        close(db, claim, inv, user.id, "The invoice was voided")


def billed_to_patient(db: Session, inv: Invoice, user: StaffUser) -> None:
    """Reception bills the patient for a visit whose claim was never sent."""
    claim = claim_for(db, inv)
    if claim is not None and claim.status in UNSENT:
        close(db, claim, inv, user.id, "The patient was billed instead")


def _patient_pays(db: Session, inv: Invoice) -> bool:
    c = db.get(Consultation, inv.consultation_id) if inv.consultation_id else None
    return c is not None and c.bill_to == "private" and not inv.medical_aid_estimate_cents


def follow_amount(db: Session, inv: Invoice, user: StaffUser) -> None:
    """The part to claim changed. A claim nobody sent is closed when there is
    nothing to claim any more, and opens again when there is."""
    claim = claim_for(db, inv)
    if claim is None:
        return
    db.refresh(claim)
    if claim.status in UNSENT and not inv.medical_aid_estimate_cents:
        close(db, claim, inv, user.id, "The patient pays for this visit")
    elif claim.status == "closed" and claim.attempt == 0 and inv.medical_aid_estimate_cents:
        if inv.status != InvoiceStatus.void:
            claim.status = "ready"
            _details(db, claim, inv)
            _mirror(claim, inv)
            _event(db, claim, "reopened", user.id, note="There is an amount to claim again")
            refresh(db, claim, inv)


def bill_to_changed(db: Session, inv: Invoice, bill_to: str | None, user: StaffUser) -> None:
    """The doctor changed who pays after signing. A claim that was sent stays as it is."""
    _lock(db, inv)
    if inv.status == InvoiceStatus.void or inv.claim_status != "not_submitted":
        return
    if inv.status == InvoiceStatus.approved:
        inv.medical_aid_estimate_cents = estimate_medical_aid(db, inv, bill_to)
    if bill_to == "private" or inv.medical_aid_estimate_cents:
        follow_amount(db, inv, user)


def settle(db: Session, claim: Claim, user: StaffUser, *, outcome: str, note: str | None = None) -> Claim:
    """Staff decide about the part the scheme didn't pay. Nothing reaches the
    patient's account without this."""
    inv = db.get(Invoice, claim.invoice_id)
    _lock(db, inv, claim)
    if claim.status not in (("part_paid",) if outcome == "dispute" else ("part_paid", "rejected")):
        raise _wrong_step(claim)
    note, left = (note or "").strip(), awaiting_medical_aid(inv)
    if outcome == "dispute":
        if not note:
            raise HTTPException(422, "Write down what you asked the scheme to correct.")
        claim.status = "submitted"
        claim.follow_up_on = local_day() + timedelta(days=FOLLOW_UP_DAYS)
        _mirror(claim, inv, note)
        _event(db, claim, "disputed", user.id, amount_cents=left, note=note)
        _end_tasks(db, claim, "Asked the scheme again", user.id)
        return claim
    if outcome == "write_off" and left:
        inv.payments.append(
            Payment(
                practice_id=inv.practice_id,
                amount_cents=left,
                method=PaymentMethod.credit_note,
                reference="Written off",
                received_by=user.id,
            )
        )
        audit.record(
            db,
            practice_id=inv.practice_id,
            actor=user.id,
            action="payment",
            entity="invoice",
            entity_id=inv.id,
            detail={"amount_cents": left, "method": "credit_note"},
        )
    claim.status, claim.follow_up_on = "closed", None
    words = "The rest was billed to the patient" if outcome == "patient_owes" else "The rest was written off"
    _mirror(claim, inv, words)
    _event(db, claim, outcome, user.id, amount_cents=left, note=note)
    _end_tasks(db, claim, words, user.id)
    return claim


# --- payments --------------------------------------------------------------------------------


def same_reference(inv: Invoice, method: PaymentMethod, reference: str | None) -> bool:
    ref = (reference or "").strip().casefold()
    return bool(ref) and any(
        p.method == method and (p.reference or "").strip().casefold() == ref for p in inv.payments
    )


def lock_for_payment(db: Session, inv: Invoice) -> None:
    _lock(db, inv)


def after_payment(db: Session, inv: Invoice, user: StaffUser, payment: Payment, note: str = "") -> None:
    """A payment was added to the invoice. Move its claim along."""
    db.flush()
    by_scheme = payment.method == PaymentMethod.medical_aid
    claim = claim_for(db, inv)
    if claim is None and by_scheme and inv.claim_status in ("not_submitted", *WAITING):
        claim = ensure_claim(db, inv)
    if claim is None or claim.status in ("closed", "paid"):
        return
    db.refresh(claim)
    settled = total_cents(inv) <= paid_cents(inv)
    if not by_scheme:
        if settled:
            close(db, claim, inv, user.id, "The account was paid in full")
        return
    claim.status = "paid" if settled or aid_paid_cents(inv) >= claim.claimed_cents else "part_paid"
    claim.responded_at, claim.follow_up_on = datetime.now(timezone.utc), None
    _mirror(claim, inv, note)
    _event(
        db,
        claim,
        claim.status,
        user.id,
        reference=payment.reference,
        amount_cents=payment.amount_cents,
        note=note,
    )
    _end_tasks(db, claim, "The scheme paid", user.id)
    if claim.status == "part_paid":
        _open_short(db, claim, inv)


def remittance(
    db: Session,
    user: StaffUser,
    *,
    scheme: str,
    reference: str,
    paid_on: date,
    items: list[tuple[str, int, str]],
) -> list[Claim]:
    """One payment from a scheme that covers several claims: ``(claim_id, cents, note)``.
    If anything about it is wrong, nothing is recorded."""
    if not items:
        raise HTTPException(422, "Choose the claims this payment is for.")
    if len({claim_id for claim_id, _, _ in items}) != len(items):
        raise HTTPException(422, "The same claim is on the list twice.")
    if not (reference := _clean(reference) or ""):
        raise HTTPException(422, "Type the payment reference from the scheme's statement.")
    if paid_on > local_day():
        raise HTTPException(422, "The payment date can't be in the future.")
    claims = {
        c.id: c
        for c in db.scalars(
            select(Claim).where(Claim.practice_id == user.practice_id, Claim.id.in_([i[0] for i in items]))
        )
    }
    if len(claims) != len(items):
        raise HTTPException(404, "Claim not found")
    done = []
    # Always in the same order, so two payments with the same claims can't block each other.
    for claim_id, cents, note in sorted(items, key=lambda i: claims[i[0]].invoice_id):
        claim, inv = claims[claim_id], db.get(Invoice, claims[claim_id].invoice_id)
        _lock(db, inv, claim)
        if claim.scheme.casefold() != scheme.strip().casefold():
            raise HTTPException(422, f"{inv.number} was claimed from {claim.scheme}, not {scheme.strip()}.")
        if same_reference(inv, PaymentMethod.medical_aid, reference):
            raise HTTPException(409, f"Payment {reference} was already recorded for {inv.number}.")
        if claim.status not in (*WAITING, "part_paid"):
            raise HTTPException(
                409,
                f"The claim for {inv.number} is {LABELS[claim.status]}, so it isn't waiting for a payment.",
            )
        if cents <= 0:
            raise HTTPException(
                422, f"If the scheme paid nothing for {inv.number}, record the claim as rejected instead."
            )
        left = total_cents(inv) - paid_cents(inv)
        if cents > left:
            raise HTTPException(
                409,
                f"{_money(cents)} is more than the {_money(left)} still open on {inv.number}. "
                "Check the scheme's statement.",
            )
        payment = Payment(
            practice_id=inv.practice_id,
            amount_cents=cents,
            method=PaymentMethod.medical_aid,
            reference=reference,
            received_by=user.id,
            received_at=_at_noon(paid_on),
        )
        inv.payments.append(payment)
        audit.record(
            db,
            practice_id=inv.practice_id,
            actor=user.id,
            action="payment",
            entity="invoice",
            entity_id=inv.id,
            detail={"amount_cents": cents, "method": "medical_aid"},
        )
        after_payment(db, inv, user, payment, note.strip())
        done.append(claim)
    return done


# --- following up ------------------------------------------------------------------------------


def follow_up_due_at(claim: Claim) -> datetime:
    return day_bounds(_at_noon(claim.follow_up_on))[1]


def change_plan(db: Session, claim: Claim, user: StaffUser, changes: dict) -> Claim:
    """Who looks after the claim, and when to ask the scheme again."""
    inv = db.get(Invoice, claim.invoice_id)
    _lock(db, inv, claim)
    if "owner_id" in changes and changes["owner_id"] != claim.owner_id:
        person = db.get(StaffUser, changes["owner_id"]) if changes["owner_id"] else None
        if changes["owner_id"]:
            if person is None or person.practice_id != claim.practice_id:
                raise HTTPException(404, "Staff member not found")
            if not person.is_active or person.role.value not in (
                "billing_admin",
                "practice_manager",
                "receptionist",
            ):
                raise HTTPException(422, "Choose someone in reception or billing, or the practice manager.")
        claim.owner_id = person.id if person else None
        _event(db, claim, "owner", user.id, note=person.full_name if person else "Nobody in particular")
    if "follow_up_on" in changes and changes["follow_up_on"] != claim.follow_up_on:
        day = changes["follow_up_on"]
        if claim.status not in WAITING:
            raise _wrong_step(claim)
        if day is None or day < local_day():
            raise HTTPException(422, "Choose today or a later day to follow up.")
        claim.follow_up_on = day
        _event(db, claim, "follow_up", user.id, note=f"Follow up on {day:%d %b %Y}")
        if day > local_day():
            close_tasks(
                db,
                claim.practice_id,
                _key(claim, "chase"),
                outcome=f"Follow up again on {day:%d %b %Y}",
                actor=user.id,
            )
    db.flush()
    return claim


def sync(db: Session, practice_id: str) -> None:
    """Give every invoice that should be claimed its claim, so none can be missed."""
    rows = db.scalars(
        select(Invoice)
        .outerjoin(Claim, Claim.invoice_id == Invoice.id)
        .outerjoin(Consultation, Consultation.id == Invoice.consultation_id)
        .where(
            Invoice.practice_id == practice_id,
            Claim.id.is_(None),
            Invoice.status != InvoiceStatus.void,
            or_(
                Invoice.claim_status.in_((*WAITING, "rejected", "partially_paid")),
                and_(
                    Invoice.claim_status == "not_submitted",
                    or_(
                        Invoice.medical_aid_estimate_cents > 0,
                        and_(Invoice.status == InvoiceStatus.draft, Consultation.bill_to == "medical_aid"),
                    ),
                ),
            ),
        )
        .options(selectinload(Invoice.lines), selectinload(Invoice.payments))
        .order_by(Invoice.id)
    ).all()
    for inv in rows:
        if inv.status == InvoiceStatus.approved and total_cents(inv) <= paid_cents(inv):
            continue
        who = member(db, db.get(Patient, inv.patient_id))
        if who.medical_aid_scheme or who.medical_aid_number:
            ensure_claim(db, inv)


def refresh_unsent(db: Session, practice_id: str, now: datetime | None = None) -> dict[str, list[Problem]]:
    """What is wrong with each claim that still has to be sent, by claim."""
    rows = db.execute(
        select(Claim, Invoice)
        .join(Invoice, Invoice.id == Claim.invoice_id)
        .where(Claim.practice_id == practice_id, Claim.status.in_(UNSENT))
        .order_by(Invoice.id)
    ).all()
    return {claim.id: refresh(db, claim, inv, now) for claim, inv in rows}


def follow_up_claims(db: Session, now: datetime | None = None) -> int:
    """Open a task for each claim without an answer by its follow-up day, and an
    urgent one for each unsent claim in the last month of its four. Commits
    practice by practice, and returns how many tasks it opened."""
    now = now or datetime.now(timezone.utc)
    today, opened = local_day(now), 0
    for practice_id in db.scalars(select(Practice.id)).all():
        sync(db, practice_id)
        refresh_unsent(db, practice_id, now)
        rows = db.execute(
            select(Claim, Invoice)
            .join(Invoice, Invoice.id == Claim.invoice_id)
            .where(
                Claim.practice_id == practice_id,
                or_(Claim.status.in_(UNSENT), and_(Claim.status.in_(WAITING), Claim.follow_up_on <= today)),
            )
            .order_by(Invoice.id)
        ).all()
        for claim, inv in rows:
            if claim.status in UNSENT:
                last_day = deadline(db, inv)
                if (
                    0 <= (last_day - today).days <= DEADLINE_DAYS
                    and not _is_open(db, claim, "deadline")
                    and not _dealt_with(db, claim, "deadline", now)
                ):
                    _open(
                        db,
                        claim,
                        inv,
                        "deadline",
                        "send_claim",
                        f"Send by {last_day:%d %b}: the claim for",
                        priority="urgent",
                        due_at=day_bounds(_at_noon(last_day))[1],
                    )
                    opened += 1
            elif not _is_open(db, claim, "chase"):
                due_at = follow_up_due_at(claim)
                if not _dealt_with(db, claim, "chase", now, due_at):
                    waiting_for = "the payment" if claim.status == "accepted" else "an answer"
                    _open(
                        db,
                        claim,
                        inv,
                        "chase",
                        "follow_up_claim",
                        f"Ask {claim.scheme} for {waiting_for}:",
                        due_at=due_at,
                    )
                    opened += 1
        db.commit()
    return opened


# --- words ----------------------------------------------------------------------------------------


def portal_status(claim: Claim) -> str:
    """What the patient sees. Never why a scheme refused, or how much it paid."""
    return {
        "ready": "Not sent to your medical aid yet",
        "needs_correction": "Not sent to your medical aid yet",
        "submitted": "Waiting for your medical aid",
        "pending": "Waiting for your medical aid",
        "accepted": "Your medical aid is going to pay",
        "rejected": "The practice is sorting it out with your medical aid",
        "part_paid": "The practice is sorting it out with your medical aid",
        "paid": "Your medical aid has paid",
        "closed": "Finished",
    }[claim.status]


def next_step(claim: Claim, problems: list[Problem]) -> str:
    """The one thing staff should do now."""
    first = next((p for p in problems if p.blocking), None)
    if claim.status in UNSENT and first:
        return first.message
    answer, money = "Wait for the scheme's answer, then record it.", "Wait for the payment, then enter it."
    if claim.follow_up_on and claim.follow_up_on <= local_day():
        answer = f"Ask {claim.scheme} for an answer, then record it."
        money = f"Ask {claim.scheme} when it will pay, then enter the payment."
    steps: dict[str, Callable[[], str]] = {
        "ready": lambda: f"Send it to {claim.scheme or 'the scheme'}, then mark it as sent.",
        "needs_correction": lambda: "Correct what is wrong, then send it.",
        "submitted": lambda: answer,
        "pending": lambda: answer,
        "accepted": lambda: money,
        "rejected": lambda: REJECTIONS.get(claim.rejection_category or "", REJECTIONS["other"])[1],
        "part_paid": lambda: "Decide about the rest: ask the scheme again, bill the patient or write it off.",
        "paid": lambda: "Nothing. The scheme has paid.",
        "closed": lambda: "Nothing. This claim is closed.",
    }
    return steps[claim.status]()


def attention(db: Session, claim: Claim, inv: Invoice) -> str:
    """Why this claim is on the "Needs attention" list, or nothing."""
    today = local_day()
    if claim.status == "rejected":
        return "Rejected"
    if claim.status == "part_paid":
        return "Paid short"
    if claim.status in WAITING and claim.follow_up_on and claim.follow_up_on <= today:
        return "No answer yet" if claim.status != "accepted" else "Not paid yet"
    if claim.status in UNSENT:
        left = (deadline(db, inv) - today).days
        if left <= DEADLINE_DAYS:
            return (
                "Deadline passed"
                if left < 0
                else "Send today"
                if left == 0
                else f"{left} day{'s'[: left != 1]} left to send"
            )
        if claim.status == "needs_correction" and not still_busy(db, inv):
            return "Needs correcting"
    return ""


def outstanding_cents(claim: Claim, inv: Invoice) -> int:
    """What the scheme still has to pay on this claim."""
    if claim.status in ("paid", "closed"):
        return 0
    return max(0, min(claim.claimed_cents - aid_paid_cents(inv), total_cents(inv) - paid_cents(inv)))


def scheme_rule(db: Session, practice_id: str, scheme: str) -> SchemeRule | None:
    return db.scalar(
        select(SchemeRule).where(SchemeRule.practice_id == practice_id, SchemeRule.scheme == scheme)
    )
