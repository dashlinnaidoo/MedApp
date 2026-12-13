from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from .models import AppointmentStatus, BookingSource, ContactChannel, Role


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- staff auth ---------------------------------------------------------
class LoginIn(BaseModel):
    email: str
    password: str
    mfa_code: str | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class StaffOut(ORM):
    id: str
    practice_id: str
    email: str
    full_name: str
    role: Role


# --- patients -----------------------------------------------------------
class PatientIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    date_of_birth: date
    id_number: str | None = None
    mobile_number: str | None = None
    email: EmailStr | None = None
    address: str | None = None
    contact_channel: ContactChannel = ContactChannel.sms
    proxy_name: str | None = None
    proxy_mobile: str | None = None
    proxy_relationship: str | None = None
    guardian_patient_id: str | None = None
    medical_aid_scheme: str | None = None
    medical_aid_plan: str | None = None
    medical_aid_number: str | None = None
    dependant_code: str | None = None
    allergies: list[str] = []
    chronic_conditions: list[str] = []
    popia_consent: bool = False


class PatientOut(ORM):
    id: str
    first_name: str
    last_name: str
    date_of_birth: date
    id_number: str | None
    mobile_number: str | None
    email: str | None
    contact_channel: ContactChannel
    proxy_name: str | None
    proxy_mobile: str | None
    guardian_patient_id: str | None
    medical_aid_scheme: str | None
    medical_aid_plan: str | None
    medical_aid_number: str | None
    dependant_code: str | None
    allergies: list[str]
    chronic_conditions: list[str]
    registered_by_staff: bool


class PatientCreated(BaseModel):
    patient: PatientOut
    possible_duplicates: list[PatientOut] = []


# --- appointments -------------------------------------------------------
class AppointmentIn(BaseModel):
    patient_id: str
    starts_at: datetime
    duration_minutes: int = Field(default=15, ge=5, le=240)
    consultation_type: str = "General consultation"
    practitioner_id: str | None = None
    source: BookingSource = BookingSource.reception


class PatientBookingIn(BaseModel):
    starts_at: datetime
    consultation_type: str = "General consultation"
    practitioner_id: str | None = None
    for_patient_id: str | None = None  # book for a dependant


class AppointmentOut(ORM):
    id: str
    patient_id: str
    practitioner_id: str | None
    starts_at: datetime
    duration_minutes: int
    consultation_type: str
    status: AppointmentStatus
    source: BookingSource
    reference: str
    checked_in_at: datetime | None


class QueueEntry(BaseModel):
    appointment: AppointmentOut
    patient_name: str
    estimated_wait_minutes: int | None


class StatusIn(BaseModel):
    status: AppointmentStatus


# --- check-in (kiosk / front desk, no phone needed) --------------------
class CheckInIn(BaseModel):
    """Either the booking reference from the SMS or appointment card,
    or ID number plus date of birth for patients with nothing to show."""

    practice_id: str
    reference: str | None = None
    id_number: str | None = None
    date_of_birth: date | None = None


class CheckInOut(BaseModel):
    first_name: str
    appointment_time: datetime
    queue_position: int
    estimated_wait_minutes: int


# --- patient sign-in ----------------------------------------------------
class OtpRequestIn(BaseModel):
    practice_id: str
    mobile_number: str


class OtpVerifyIn(BaseModel):
    practice_id: str
    mobile_number: str
    code: str
