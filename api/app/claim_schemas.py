"""What the claims, benefit check and receipt endpoints take and give."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Via = Literal["website", "software", "email", "phone", "paper", "other"]
Cents = Annotated[int, Field(ge=0, le=100_000_000)]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ClaimSentIn(BaseModel):
    via: Via | None = None
    reference: str | None = Field(default=None, max_length=100)
    # Empty means today.
    sent_on: date | None = None
    confirm_warnings: bool = False


class ClaimAnswerIn(BaseModel):
    status: Literal["pending", "accepted", "rejected"]
    reference: str | None = Field(default=None, max_length=100)
    approved_cents: Cents | None = None
    category: str | None = None
    reason: str | None = Field(default=None, max_length=300)
    note: str | None = Field(default=None, max_length=1000)


class ClaimSettleIn(BaseModel):
    outcome: Literal["patient_owes", "dispute", "write_off"]
    note: str | None = Field(default=None, max_length=1000)


class ClaimPlanIn(BaseModel):
    owner_id: str | None = None
    follow_up_on: date | None = None


class RemittanceItemIn(BaseModel):
    claim_id: str
    paid_cents: Cents
    note: str = Field(default="", max_length=300)


class RemittanceIn(BaseModel):
    scheme: str = Field(min_length=1, max_length=100)
    reference: str = Field(min_length=1, max_length=100)
    paid_on: date
    items: list[RemittanceItemIn] = Field(max_length=200)


class ProblemOut(ORM):
    code: str
    message: str
    fix_link: str | None
    blocking: bool


class ClaimEventOut(ORM):
    event: str
    status: str
    reference: str | None
    amount_cents: int | None
    note: str
    actor_name: str
    at: datetime


class BenefitCheckIn(BaseModel):
    membership_status: Literal["active", "suspended", "ended", "unknown"]
    valid_until: date | None = None
    benefits: str = Field(default="", max_length=2000)
    covers_cents: Cents | None = None
    copay_cents: Cents | None = None
    authorisation_required: bool = False
    authorisation_number: str | None = Field(default=None, max_length=60)
    checked_via: str = Field(default="", max_length=40)
    reference: str | None = Field(default=None, max_length=100)
    appointment_id: str | None = None
    # The details here were compared with the patient's card.
    card_matches: bool = False


class BenefitCheckOut(ORM):
    id: str
    patient_id: str
    appointment_id: str | None
    membership_status: str
    valid_until: date | None
    benefits: str
    covers_cents: int | None
    copay_cents: int | None
    authorisation_required: bool
    authorisation_number: str | None
    checked_via: str
    reference: str | None
    checked_by_name: str
    checked_at: datetime


class ClaimOut(BaseModel):
    id: str
    invoice_id: str
    invoice_number: str
    patient_id: str
    patient_name: str
    scheme: str
    member_number: str
    status: str
    service_date: date
    claim_deadline: date
    claimed_cents: int
    approved_cents: int | None
    scheme_paid_cents: int
    outstanding_cents: int
    submitted_at: datetime | None
    submitted_via: str | None
    scheme_reference: str | None
    rejection_category: str | None
    rejection_label: str
    rejection_reason: str | None
    follow_up_on: date | None
    owner_id: str | None
    owner_name: str
    attempt: int
    # Why it needs somebody now. Empty when it doesn't.
    attention: str
    next_step: str


class ClaimDetailOut(ClaimOut):
    doctor_name: str
    dependant_code: str | None
    invoice_status: str
    icd10_codes: list[str]
    lines: list["ClaimLineOut"]
    invoice_total_cents: int
    advice: str
    problems: list[ProblemOut]
    events: list[ClaimEventOut]
    how_to_claim: str
    benefit_check: BenefitCheckOut | None


class ClaimLineOut(ORM):
    code: str
    description: str
    quantity: int
    unit_cents: int


class CountOut(BaseModel):
    count: int
    cents: int


class ClaimSummaryOut(BaseModel):
    attention: int
    to_send: CountOut
    waiting: CountOut
    accepted: CountOut
    rejected: CountOut


class RejectionOut(BaseModel):
    value: str
    label: str
    advice: str


class ClaimOptionsOut(BaseModel):
    rejections: list[RejectionOut]


class SchemeRuleIn(BaseModel):
    scheme: str = Field(min_length=1, max_length=100)
    how_to_claim: str = Field(max_length=2000)


class SchemeRuleOut(ORM):
    scheme: str
    required_documents: list
    how_to_claim: str
    authorisation_note: str


class ReceiptPracticeOut(ORM):
    name: str
    bhf_practice_number: str | None
    address: str | None
    phone: str | None
    email: str | None
    vat_number: str | None


class ReceiptOut(BaseModel):
    id: str
    number: str
    practice: ReceiptPracticeOut
    invoice_number: str
    invoice_total_cents: int
    patient_name: str
    account_holder_name: str
    service_date: date
    amount_cents: int
    method: str
    reference: str | None
    received_at: datetime
    received_by_name: str
