"""What the screens send and get for arrival, waiting and the consultation."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field

from .claim_schemas import BenefitCheckOut
from .schemas import ORM, AppointmentOut, DocumentOut, Prescription


class StaffAppointmentOut(AppointmentOut):
    """A visit as staff see it. Patients get ``AppointmentOut``, without these."""

    nurse_prep: str | None = None
    # What the patient is waiting for, in words. Only for patients who are here today.
    holding_up: str | None = None


class BlockerOut(ORM):
    # payment, bill, medical_aid, forms, vitals or doctor_busy
    key: str
    label: str
    fix_link: str


class QueueRowOut(BaseModel):
    appointment: StaffAppointmentOut
    patient_name: str
    estimated_wait_minutes: int
    # Among the patients for the same doctor; 1 is next.
    place: int


class WaitingNowOut(BaseModel):
    """A family member in the waiting room, as the patient's own phone shows it."""

    appointment_id: str
    patient_name: str
    status: str
    place: int
    minutes: int


class NursePrepIn(BaseModel):
    text: str = Field(default="", max_length=200)


class WaitStats(BaseModel):
    visits: int = 0
    average_minutes: int | None = None
    longest_minutes: int | None = None


class WaitRow(BaseModel):
    name: str
    nurse: WaitStats
    doctor: WaitStats


class WaitingReportOut(BaseModel):
    from_day: date
    to_day: date
    nurse: WaitStats
    doctor: WaitStats
    by_doctor: list[WaitRow]
    by_hour: list[WaitRow]


# --- the check-in poster --------------------------------------------------------


class PosterOut(BaseModel):
    practice_name: str
    url: str
    # The picture: one SVG path in a square of ``size`` units, white border included.
    size: int
    path: str


class ArriveIn(BaseModel):
    code: str = Field(max_length=60)
    # Which visit, when the family has more than one today.
    appointment_id: str | None = None


class ArriveVisitOut(BaseModel):
    appointment_id: str
    patient_name: str
    starts_at: datetime
    consultation_type: str
    practitioner_name: str
    here: bool


class ArriveOut(BaseModel):
    # checked_in, already_here or choose
    state: str
    visits: list[ArriveVisitOut]


# --- the consultation screen ------------------------------------------------------


class PastVisitOut(BaseModel):
    consultation_id: str
    seen_on: datetime
    doctor_name: str
    reason: str
    diagnoses: list[dict]


class MedicineOut(BaseModel):
    prescription: Prescription
    prescribed_on: date
    until: date | None
    # current, past, or unknown when the script doesn't say for how long
    state: str
    doctor_name: str


class SummaryResultOut(ORM):
    id: str
    kind: str
    title: str
    taken_on: date
    finding: str
    values: list[dict]
    impression: str
    reviewed_at: datetime | None


class ClinicalSummaryOut(BaseModel):
    allergies: list[str]
    chronic_conditions: list[str]
    visits: list[PastVisitOut]
    medicines: list[MedicineOut]
    results: list[SummaryResultOut]
    documents: list[DocumentOut]
    benefits: BenefitCheckOut | None


# --- referral letters -------------------------------------------------------------


class ReferralIn(BaseModel):
    to_name: str = Field(min_length=1, max_length=200)
    to_speciality: str = Field(default="", max_length=100)
    reason: str = Field(default="", max_length=2000)
    # Made up by the screen for each new letter, so a double tap makes one.
    request_id: UUID | None = None


class ReferralUpdate(BaseModel):
    to_name: str | None = Field(default=None, min_length=1, max_length=200)
    to_speciality: str | None = Field(default=None, max_length=100)
    reason: str | None = Field(default=None, max_length=2000)
    letter: str | None = Field(default=None, max_length=20000)


class ReferralIssueIn(BaseModel):
    # When to ask whether the patient has been seen.
    follow_up_on: date | None = None


class ReferralOut(ORM):
    id: str
    patient_id: str
    consultation_id: str | None
    to_name: str
    to_speciality: str
    reason: str
    letter: str
    status: str
    issued_at: datetime | None
    follow_up_on: date | None
    created_at: datetime
    practitioner_name: str = ""
    practitioner_hpcsa_number: str | None = None
    practitioner_qualification: str | None = None
