"""Forms and answers for everything before the visit: kinds of visit, urgent
times, moving a booking, the waiting list and getting ready."""

from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from .schemas import ORM, AppointmentOut, FormError, PersonChecks, _practice_time


def _trim(v):
    return v.strip() if isinstance(v, str) else v


# --- kinds of visit and urgent times -----------------------------------------
class VisitTypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    minutes: int = Field(default=15, ge=5, le=240)
    online: bool = True
    active: bool = True
    tariff_code: str | None = Field(default=None, max_length=20)
    order: int = Field(default=0, ge=0, le=1000)

    _name = field_validator("name", mode="before")(classmethod(lambda cls, v: _trim(v)))


class VisitTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    minutes: int | None = Field(default=None, ge=5, le=240)
    online: bool | None = None
    active: bool | None = None
    tariff_code: str | None = Field(default=None, max_length=20)
    order: int | None = Field(default=None, ge=0, le=1000)

    _name = field_validator("name", mode="before")(classmethod(lambda cls, v: _trim(v)))


class VisitTypeOut(ORM):
    id: str
    name: str
    minutes: int
    online: bool
    active: bool
    tariff_code: str | None
    order: int


class PortalVisitTypeOut(BaseModel):
    name: str
    minutes: int
    # Only when the practice shows this price to patients.
    price_cents: int | None = None


class UrgentSlotIn(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start_time: time
    minutes: int = Field(default=15, ge=5, le=240)


class UrgentSlotOut(ORM):
    weekday: int
    start_time: time
    minutes: int


# --- moving a booking ----------------------------------------------------------
class MoveIn(BaseModel):
    starts_at: datetime
    # Empty keeps the doctor.
    practitioner_id: str | None = None

    _local = field_validator("starts_at", mode="after")(classmethod(lambda cls, v: _practice_time(v)))


# --- waiting list --------------------------------------------------------------
PartOfDay = Literal["any", "morning", "afternoon"]


class WaitlistIn(BaseModel):
    # Empty means any doctor.
    practitioner_id: str | None = None
    from_day: date
    to_day: date
    part_of_day: PartOfDay = "any"
    visit_type: str = Field(default="", max_length=100)


class PortalWaitlistIn(WaitlistIn):
    for_patient_id: str | None = None


class StaffWaitlistIn(WaitlistIn):
    patient_id: str


class WaitlistUpdate(BaseModel):
    practitioner_id: str | None = None
    from_day: date | None = None
    to_day: date | None = None
    part_of_day: PartOfDay | None = None
    visit_type: str | None = Field(default=None, max_length=100)


class OfferOut(ORM):
    id: str
    practitioner_id: str
    practitioner_name: str = ""
    starts_at: datetime
    duration_minutes: int
    expires_at: datetime


class WaitlistOut(ORM):
    id: str
    patient_id: str
    patient_name: str = ""
    patient_mobile: str | None = None
    practitioner_id: str | None
    practitioner_name: str = ""
    from_day: date
    to_day: date
    part_of_day: str
    visit_type: str
    status: str
    created_at: datetime
    # A time waiting for this patient's answer.
    offer: OfferOut | None = None


# --- the practice's forms --------------------------------------------------------
class Question(BaseModel):
    # Empty for a new question. Keep it when only the wording changes.
    id: str = Field(default="", max_length=40)
    label: str = Field(min_length=1, max_length=300)
    type: Literal["text", "long_text", "yes_no", "choice", "date"] = "text"
    required: bool = False
    options: list[str] = Field(default=[], max_length=30)

    _label = field_validator("label", mode="before")(classmethod(lambda cls, v: _trim(v)))

    @field_validator("options")
    @classmethod
    def _tidy(cls, v: list[str]):
        return list(dict.fromkeys(o.strip()[:200] for o in v if o.strip()))


def _questions(v: list[Question] | None):
    if v is None:
        return v
    if not v:
        raise FormError("Add at least one question.")
    for q in v:
        if q.type == "choice" and len(q.options) < 2:
            raise FormError(f'"{q.label}" needs at least two choices.')
    return v


class FormIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    intro: str = Field(default="", max_length=5000)
    questions: list[Question] = Field(max_length=60)
    applies_to: Literal["new", "all"] = "all"
    active: bool = True

    _title = field_validator("title", mode="before")(classmethod(lambda cls, v: _trim(v)))
    _check = field_validator("questions")(classmethod(lambda cls, v: _questions(v)))


class FormUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    intro: str | None = Field(default=None, max_length=5000)
    questions: list[Question] | None = Field(default=None, max_length=60)
    applies_to: Literal["new", "all"] | None = None
    active: bool | None = None

    _title = field_validator("title", mode="before")(classmethod(lambda cls, v: _trim(v)))
    _check = field_validator("questions")(classmethod(lambda cls, v: _questions(v)))


class FormOut(ORM):
    id: str
    title: str
    intro: str
    questions: list[Question]
    applies_to: str
    active: bool
    version: int


class AnswerOut(BaseModel):
    question: str
    answer: str


class FormResponseOut(BaseModel):
    """What a patient answered, beside the questions as they were then."""

    id: str
    title: str
    version: int
    answers: list[AnswerOut]
    signed_name: str
    on_paper: bool
    submitted_at: datetime


# --- getting ready ---------------------------------------------------------------
class PrepareHello(BaseModel):
    """All a link shows before the date of birth is given."""

    practice_name: str
    practice_phone: str | None


class BirthDateIn(BaseModel):
    date_of_birth: date


class PrepSessionOut(BaseModel):
    access_token: str


class PrepDetailsIn(PersonChecks):
    """No cellphone number: it is how the patient signs in."""

    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=500)
    proxy_name: str | None = Field(default=None, max_length=200)
    proxy_mobile: str | None = None
    proxy_relationship: str | None = Field(default=None, max_length=50)
    medical_aid_scheme: str | None = Field(default=None, max_length=100)
    medical_aid_plan: str | None = Field(default=None, max_length=100)
    medical_aid_number: str | None = Field(default=None, max_length=50)
    dependant_code: str | None = Field(default=None, max_length=5)


class SignIn(BaseModel):
    signed_name: str = Field(min_length=2, max_length=200)

    _name = field_validator("signed_name", mode="before")(classmethod(lambda cls, v: _trim(v)))


class FormAnswersIn(SignIn):
    answers: dict[str, str]


class CostIn(BaseModel):
    # The price the patient was looking at.
    fee_cents: int = Field(ge=0)


class PrepFormOut(BaseModel):
    id: str
    title: str
    intro: str
    questions: list[Question]
    done: bool


class PrepCostOut(BaseModel):
    code: str
    description: str
    fee_cents: int
    aid_cents: int
    # None while the medical aid's part isn't known.
    patient_cents: int | None
    # checked, not_checked, private, inactive
    basis: str


class PrepDetailsOut(ORM):
    mobile_number: str | None
    email: str | None
    address: str | None
    proxy_name: str | None
    proxy_mobile: str | None
    proxy_relationship: str | None
    medical_aid_scheme: str | None
    medical_aid_plan: str | None
    medical_aid_number: str | None
    dependant_code: str | None


class PrepOut(BaseModel):
    appointment_id: str
    starts_at: datetime
    doctor_name: str
    visit_type: str
    reference: str
    practice_name: str
    practice_phone: str | None
    patient_name: str
    # A parent or guardian is doing this, so they sign with their own name.
    for_child: bool
    details: PrepDetailsOut
    # False when this contact person receives the patient's messages: only the practice changes them.
    can_change_contact_person: bool
    details_confirmed_at: datetime | None
    forms: list[PrepFormOut]
    consent_at: datetime | None
    cost: PrepCostOut | None
    cost_accepted_at: datetime | None
    all_done: bool


class LinkSentOut(BaseModel):
    url: str


# --- is the visit ready? -----------------------------------------------------------
class ReadyItemOut(ORM):
    key: str
    label: str
    state: str
    detail: str
    fix_link: str


class ReadinessOut(ORM):
    ready: bool
    items: list[ReadyItemOut]


class VisitReadinessOut(ReadinessOut):
    appointment: AppointmentOut


class SchemeRuleIn(BaseModel):
    scheme: str = Field(min_length=1, max_length=100)
    # "medical_aid_card", "prescription", "sick_note", or words in the title of a scan.
    required_documents: list[str] = Field(default=[], max_length=20)
    how_to_claim: str = Field(default="", max_length=5000)
    authorisation_note: str = Field(default="", max_length=5000)

    _scheme = field_validator("scheme", mode="before")(classmethod(lambda cls, v: _trim(v)))

    @field_validator("required_documents")
    @classmethod
    def _tidy(cls, v: list[str]):
        return list(dict.fromkeys(d.strip()[:100] for d in v if d.strip()))


class SchemeRuleOut(ORM):
    id: str
    scheme: str
    required_documents: list[str]
    how_to_claim: str
    authorisation_note: str
