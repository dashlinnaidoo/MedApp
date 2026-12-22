"""Demo claims in every status, benefit checks and how to claim from three made-up schemes."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from . import claims
from .config import get_settings
from .models import BenefitCheck, Claim, ClaimEvent, Patient, Payment, SchemeRule, StaffUser

ASTHMA = [{"code": "J45.9", "description": "Asthma, unspecified"}]
FLU = [{"code": "J06.9", "description": "Acute upper respiratory infection, unspecified"}]
PRESSURE = [{"code": "I10", "description": "Essential (primary) hypertension"}]
VISIT = [{"code": "0190", "description": "GP consultation, level 1", "quantity": 1}]
LONG_VISIT = [{"code": "0191", "description": "GP consultation, level 2", "quantity": 1}]


def demo_claims(db: Session, *, doctor: StaffUser, billing: StaffUser, sarah: Patient, lily: Patient, maria: Patient,
                joseph: Patient, consult, approve, today: date) -> None:
    """``consult`` and ``approve`` are the seed's own helpers for a signed visit and its invoice."""
    pid, tz = billing.practice_id, ZoneInfo(get_settings().practice_timezone)

    def moment(days_ago: int, hour: int = 10) -> datetime:
        return datetime.combine(today - timedelta(days=days_ago), time(hour), tzinfo=tz).astimezone(timezone.utc)

    for scheme, how in (
        ("Sunrise Health", "Provider website, under Submit a claim. Write down the reference it shows.\nAnswers take about 5 working days."),
        ("Karoo Medical Scheme", "Email the claim form as a PDF. They answer by email with a reference."),
        ("Protea Health", "Phone first for an authorisation number, then use their provider website."),
    ):
        rule = db.query(SchemeRule).filter_by(practice_id=pid, scheme=scheme).first()
        if rule is None:
            rule = SchemeRule(practice_id=pid, scheme=scheme, required_documents=[], authorisation_note="")
            db.add(rule)
        rule.how_to_claim = how
    db.add(BenefitCheck(practice_id=pid, patient_id=sarah.id, membership_status="active", covers_cents=40000,
                        copay_cents=5000, benefits="4 GP visits left this year", checked_via="Phone", reference="Call 88213",
                        valid_until=date(today.year, 12, 31), checked_by_name="Thandi Mokoena", checked_at=moment(1)))
    db.add(BenefitCheck(practice_id=pid, patient_id=maria.id, membership_status="active", benefits="Chronic visits are covered",
                        checked_via="Scheme's website", checked_by_name=billing.full_name, checked_at=moment(20)))

    def visit(patient: Patient, days_ago: int, diagnoses: list, procedures: list = VISIT, final: bool = True):
        _, inv = consult(patient, doctor, None, moment(days_ago), symptoms="Seen by the doctor", diagnoses=diagnoses,
                         procedures=procedures, vitals={"pulse": 76}, bill_to="medical_aid")
        if final:
            approve(inv, moment(days_ago, 11))
        db.flush()
        return inv

    def send(inv, days_ago: int, reference: str) -> Claim:
        claim = claims.ensure_claim(db, inv)
        claims.mark_sent(db, claim, billing, via="website", reference=reference, sent_on=today - timedelta(days=days_ago),
                         confirm_warnings=True)
        backdate(claim, days_ago)
        return claim

    def answer(claim: Claim, days_ago: int, status: str, **kw) -> None:
        claims.record_response(db, claim, billing, status=status, **kw)
        backdate(claim, days_ago)

    def paid(claim: Claim, inv, days_ago: int, cents: int) -> None:
        claims.lock_for_payment(db, inv)
        x = Payment(practice_id=pid, amount_cents=cents, method="medical_aid", reference=f"SH-{today:%y%m}-{days_ago}",
                    received_by=billing.id, received_at=moment(days_ago))
        inv.payments.append(x)
        claims.after_payment(db, inv, billing, x)
        backdate(claim, days_ago)

    def backdate(claim: Claim, days_ago: int) -> None:
        db.flush()
        last = db.query(ClaimEvent).filter_by(claim_id=claim.id).order_by(ClaimEvent.id.desc()).first()
        last.at = moment(days_ago, 14)
        db.flush()

    # Sent two weeks ago without an answer, so it needs a phone call.
    send(visit(maria, 16, ASTHMA), 15, "SH-40012")
    late = db.query(Claim).filter_by(scheme_reference="SH-40012").one()
    late.follow_up_on = today - timedelta(days=1)
    send(visit(sarah, 4, FLU), 3, "SH-40177")
    busy = send(visit(maria, 9, ASTHMA), 8, "SH-40102")
    answer(busy, 6, "pending", note="They want five more days")
    accepted = send(visit(sarah, 13, FLU, LONG_VISIT), 12, "SH-40055")
    answer(accepted, 7, "accepted")
    rejected = send(visit(lily, 22, FLU), 21, "SH-39871")
    answer(rejected, 14, "rejected", category="dependant_code", reason="Dependant 02 not found on this membership")
    inv = visit(maria, 30, ASTHMA, LONG_VISIT)
    paid(send(inv, 29, "SH-39544"), inv, 10, 41000)
    inv = visit(sarah, 45, FLU)
    paid(send(inv, 44, "SH-39020"), inv, 33, 40000)
    inv = visit(maria, 60, ASTHMA)
    closed = send(inv, 59, "SH-38611")
    answer(closed, 50, "rejected", category="benefits_exhausted")
    claims.settle(db, closed, billing, outcome="patient_owes")
    backdate(closed, 49)
    # Not sent yet: one with a month to go, one whose card must still be checked, and an ordinary one.
    claims.ensure_claim(db, visit(lily, 100, FLU))
    claims.ensure_claim(db, visit(joseph, 6, PRESSURE))
    claims.ensure_claim(db, visit(sarah, 1, FLU))
    db.commit()
    claims.follow_up_claims(db)
