"""Forms and answers for everything before the visit: kinds of visit, urgent
times, moving a booking, the waiting list and getting ready."""

from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from .schemas import ORM, FormError, PersonChecks, _practice_time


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
