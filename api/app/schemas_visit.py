"""What the screens send and get for arrival, waiting and the consultation."""

from datetime import date, datetime

from pydantic import BaseModel, Field

from .schemas import ORM, AppointmentOut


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
