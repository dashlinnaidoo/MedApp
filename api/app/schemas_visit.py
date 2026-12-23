"""What the screens send and get for arrival, waiting and the consultation."""

from datetime import date

from pydantic import BaseModel, Field

from .schemas import AppointmentOut


class StaffAppointmentOut(AppointmentOut):
    """A visit as staff see it. Patients get ``AppointmentOut``, without these."""

    nurse_prep: str | None = None
    # What the patient is waiting for, in words. Only for patients who are here today.
    holding_up: str | None = None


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
