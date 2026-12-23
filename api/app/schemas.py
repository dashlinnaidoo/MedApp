import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from .models import AppointmentStatus, BookingSource, ContactChannel, DocumentKind, ResultKind, Role
from .phone import normalise_za_mobile


class FormError(ValueError):
    """A form problem whose message is already plain language, shown as it is."""


class PersonChecks(BaseModel):
    """Checks shared by every form that captures a patient's own details."""

    @field_validator("first_name", "last_name", mode="before", check_fields=False)
    @classmethod
    def _trim_name(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("date_of_birth", check_fields=False)
    @classmethod
    def _born_already(cls, v: date | None):
        # A day's grace: just after midnight here it is still yesterday in UTC.
        if v is not None and v > datetime.now(timezone.utc).date() + timedelta(days=1):
            raise FormError("Date of birth can't be in the future.")
        return v

    @field_validator("id_number", check_fields=False)
    @classmethod
    def _id_without_spaces(cls, v: str | None):
        return clean_id(v)

    @field_validator("mobile_number", "proxy_mobile", check_fields=False)
    @classmethod
    def _real_mobile(cls, v: str | None, info):
        if v is None or not v.strip():
            return None
        digits = normalise_za_mobile(v)
        if not re.fullmatch(r"\+\d{9,15}", digits or ""):
            whose = "The contact person's cellphone number" if info.field_name == "proxy_mobile" \
                else "The cellphone number"
            raise FormError(f"{whose} doesn't look right. Please check it, e.g. 082 123 4567.")
        return v


def clean_id(v: str | None) -> str | None:
    """ID, passport and permit numbers are stored and looked up without spaces."""
    return re.sub(r"\s", "", v) or None if v else None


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
    hpcsa_number: str | None = None
    qualification: str | None = None


# --- patients -----------------------------------------------------------
class PatientIn(PersonChecks):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    date_of_birth: date
    sex: Literal["female", "male", "other"] | None = None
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
    sex: str | None = None
    id_number: str | None
    mobile_number: str | None
    email: str | None
    # Prescriptions must show the patient's address (Medicines Act reg 33).
    address: str | None = None
    contact_channel: ContactChannel
    proxy_name: str | None
    proxy_mobile: str | None
    proxy_relationship: str | None = None
    guardian_patient_id: str | None
    medical_aid_scheme: str | None
    medical_aid_plan: str | None
    medical_aid_number: str | None
    dependant_code: str | None
    allergies: list[str]
    chronic_conditions: list[str]
    registered_by_staff: bool
    popia_consent_at: datetime | None = None
    medical_aid_verified_at: datetime | None = None
    medical_aid_verified_by: str | None = None
    main_member_name: str | None = None
    main_member_id_number: str | None = None


class MedicalAidVerifyIn(BaseModel):
    verified: bool = True


class ToVerifyOut(BaseModel):
    patient: PatientOut
    appointment_id: str
    starts_at: datetime
    has_medical_aid: bool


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
    # Moving a booking: the old one is cancelled together with making this one.
    replaces_id: str | None = None
    # The time was picked from the open times, so say so when someone else just took it.
    only_if_open: bool = False

    _local = field_validator("starts_at", mode="after")(classmethod(lambda cls, v: _practice_time(v)))


def _practice_time(v: datetime) -> datetime:
    """A time sent without a time zone means the practice's local time."""
    if isinstance(v, datetime) and v.tzinfo is None:
        from zoneinfo import ZoneInfo

        from .config import get_settings
        return v.replace(tzinfo=ZoneInfo(get_settings().practice_timezone))
    return v


class PatientBookingIn(BaseModel):
    starts_at: datetime
    consultation_type: str = "General consultation"
    practitioner_id: str | None = None
    for_patient_id: str | None = None  # book for a dependant

    _local = field_validator("starts_at", mode="after")(classmethod(lambda cls, v: _practice_time(v)))


class AppointmentOut(ORM):
    id: str
    patient_id: str
    practitioner_id: str | None
    practitioner_name: str = ""
    starts_at: datetime
    duration_minutes: int
    consultation_type: str
    status: AppointmentStatus
    source: BookingSource
    reference: str
    checked_in_at: datetime | None
    patient_name: str = ""
    called_at: datetime | None = None
    called_to: str | None = None
    called_by_name: str | None = None
    called_room: str | None = None
    has_medical_aid: bool = False
    medical_aid_verified: bool = False
    calendar_path: str = ""


class StatusIn(BaseModel):
    status: AppointmentStatus
    # e.g. why reception cancelled, kept in the audit trail.
    reason: str | None = Field(default=None, max_length=200)


# --- check-in (kiosk / front desk, no phone needed) --------------------
class CallIn(BaseModel):
    # e.g. "Room 2". Defaults to the nurse's room or the consulting room.
    room: str | None = Field(default=None, max_length=50)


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
    code: str = Field(max_length=20)


# --- staff & calendars --------------------------------------------------
class StaffIn(BaseModel):
    email: EmailStr
    full_name: str
    role: Role
    password: str = Field(min_length=10)
    hpcsa_number: str | None = Field(default=None, max_length=20)
    qualification: str | None = Field(default=None, max_length=100)


class StaffUpdate(BaseModel):
    full_name: str | None = None
    role: Role | None = None
    is_active: bool | None = None
    hpcsa_number: str | None = Field(default=None, max_length=20)
    qualification: str | None = Field(default=None, max_length=100)


class PracticeIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    bhf_practice_number: str | None = Field(default=None, max_length=20)
    address: str | None = None
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=254)
    vat_number: str | None = Field(default=None, max_length=20)


class StaffListOut(StaffOut):
    is_active: bool
    mfa_enabled: bool


class MeOut(StaffOut):
    mfa_enabled: bool = False
    # Until they do, their sign-in only works for setting it up.
    must_set_up_mfa: bool = False


class MfaSetupIn(BaseModel):
    code: str | None = Field(default=None, max_length=20)


class MfaCodeIn(BaseModel):
    code: str = Field(max_length=20)


class MfaSetupOut(BaseModel):
    secret: str
    otpauth_uri: str


class ScheduleBlock(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time
    slot_minutes: int = Field(default=15, ge=5, le=120)


class DayOffIn(BaseModel):
    # Empty means the whole practice is closed.
    practitioner_id: str | None = None
    first_day: date
    last_day: date
    reason: str | None = Field(default=None, max_length=100)


class DayOffOut(ORM):
    id: str
    practitioner_id: str | None
    first_day: date
    last_day: date
    reason: str | None


class HolidayOut(BaseModel):
    day: date
    name: str


class WorkCalendarOut(BaseModel):
    """Everything that decides when a doctor can be booked."""

    schedule: list[ScheduleBlock]
    works_public_holidays: bool
    days_off: list[DayOffOut]
    holidays: list[HolidayOut]
    # Patients already booked on a day that is now closed.
    to_move: list[AppointmentOut]


class HolidayWorkIn(BaseModel):
    works_public_holidays: bool


class PracticeNameOut(BaseModel):
    name: str


class ClosedOut(BaseModel):
    """Why nobody can book this doctor on a day, or null when it's a normal day."""

    reason: str | None


class PractitionerOut(BaseModel):
    id: str
    full_name: str


# --- patients (update) --------------------------------------------------
class PatientUpdate(PersonChecks):
    sex: Literal["female", "male", "other"] | None = None
    mobile_number: str | None = None
    email: EmailStr | None = None
    address: str | None = None
    contact_channel: ContactChannel | None = None
    proxy_name: str | None = None
    proxy_mobile: str | None = None
    proxy_relationship: str | None = None
    medical_aid_scheme: str | None = None
    medical_aid_plan: str | None = None
    medical_aid_number: str | None = None
    dependant_code: str | None = None
    main_member_name: str | None = None
    main_member_id_number: str | None = None
    allergies: list[str] | None = None
    chronic_conditions: list[str] | None = None


class StaffPatientUpdate(PatientUpdate):
    # Reception ticks this when the patient consents after registration.
    popia_consent: Literal[True] | None = None


# --- consultations ------------------------------------------------------
class Diagnosis(BaseModel):
    code: str
    description: str = ""


class Procedure(BaseModel):
    code: str
    description: str = ""
    quantity: int = Field(default=1, ge=1)


class Prescription(BaseModel):
    medicine: str
    dose: str = ""
    # Picked from dropdowns in the apps; older prescriptions only have dose.
    route: str = ""
    frequency: str = ""
    duration: str = ""
    quantity: str = ""
    repeats: int = Field(default=0, ge=0, le=11)
    instructions: str = ""


class Vitals(BaseModel):
    bp_systolic: int | None = Field(default=None, ge=40, le=300)
    bp_diastolic: int | None = Field(default=None, ge=20, le=200)
    pulse: int | None = Field(default=None, ge=20, le=250)
    temperature_c: float | None = Field(default=None, ge=30, le=45)
    resp_rate: int | None = Field(default=None, ge=4, le=80)
    spo2: int | None = Field(default=None, ge=50, le=100)
    weight_kg: float | None = Field(default=None, ge=0.3, le=400)
    height_cm: float | None = Field(default=None, ge=20, le=250)
    glucose_mmol: float | None = Field(default=None, ge=0.5, le=50)

    @model_validator(mode="after")
    def _bp_right_way_round(self):
        if self.bp_systolic and self.bp_diastolic and self.bp_diastolic >= self.bp_systolic:
            raise FormError("BP diastolic must be lower than BP systolic. Were the two swapped?")
        return self


class ConsultationStart(BaseModel):
    appointment_id: str | None = None
    patient_id: str | None = None


class ConsultationUpdate(BaseModel):
    vitals: Vitals | None = None
    symptoms: str | None = None
    examination: str | None = None
    diagnoses: list[Diagnosis] | None = None
    procedures: list[Procedure] | None = None
    treatment_plan: str | None = None
    prescriptions: list[Prescription] | None = None
    follow_up: str | None = None
    sick_note_days: int | None = Field(default=None, ge=0, le=60)
    sick_note_from: date | None = None
    sick_note_fitness: Literal["unfit", "light_duty"] | None = None
    sick_note_show_diagnosis: bool | None = None
    notes: str | None = None
    patient_summary: str | None = None
    bill_to: Literal["medical_aid", "private", "no_charge"] | None = None
    billing_note: str | None = None
    procedures_note: str | None = None
    # Required when changing a signed consultation.
    amendment_reason: str | None = None
    # The version the screen started from. An older one is refused, so nothing newer is lost.
    base_version: int | None = None
    # The screen saved by itself while somebody typed.
    autosave: bool = False

    @model_validator(mode="after")
    def _autosave_says_from_what(self):
        if self.autosave and self.base_version is None:
            raise FormError("Reload this page to keep saving.")
        return self


class SignIn(BaseModel):
    base_version: int | None = None


class ConsultationOut(ORM):
    id: str
    patient_id: str
    appointment_id: str | None
    practitioner_id: str | None
    status: str
    vitals: dict
    symptoms: str
    examination: str
    diagnoses: list[dict]
    procedures: list[dict]
    treatment_plan: str
    prescriptions: list[dict]
    follow_up: str
    sick_note_days: int | None
    sick_note_from: date | None = None
    sick_note_fitness: str = "unfit"
    sick_note_show_diagnosis: bool = False
    practitioner_name: str = ""
    practitioner_hpcsa_number: str | None = None
    practitioner_qualification: str | None = None
    notes: str = ""
    patient_summary: str = ""
    bill_to: str | None = None
    billing_note: str = ""
    procedures_note: str = ""

    @field_validator("notes", "patient_summary", "billing_note", "procedures_note", mode="before")
    @classmethod
    def _text_default(cls, v):
        return v or ""

    @field_validator("sick_note_fitness", mode="before")
    @classmethod
    def _fitness_default(cls, v):
        return v or "unfit"

    @field_validator("sick_note_show_diagnosis", mode="before")
    @classmethod
    def _show_default(cls, v):
        return bool(v)
    version: int
    signed_at: datetime | None
    created_at: datetime


class VersionOut(ORM):
    version: int
    snapshot: dict
    edited_by: str
    reason: str | None
    edited_at: datetime


# --- billing ------------------------------------------------------------
class TariffIn(BaseModel):
    code: str
    description: str
    amount_cents: int = Field(ge=0)


class TariffOut(ORM):
    code: str
    description: str
    amount_cents: int


class InvoiceLineIn(BaseModel):
    code: str
    description: str
    quantity: int = Field(default=1, ge=1)
    unit_cents: int = Field(ge=0)


class InvoiceLineOut(ORM):
    code: str
    description: str
    quantity: int
    unit_cents: int


class InvoiceUpdate(BaseModel):
    lines: list[InvoiceLineIn] | None = None
    medical_aid_estimate_cents: int | None = Field(default=None, ge=0)


class PaymentIn(BaseModel):
    amount_cents: int = Field(gt=0)
    method: str
    reference: str | None = None


class PaymentOut(ORM):
    id: str
    amount_cents: int
    method: str
    reference: str | None
    received_at: datetime


class InvoiceOut(BaseModel):
    id: str
    number: str
    patient_id: str
    patient_name: str
    account_holder_id: str
    consultation_id: str | None
    status: str
    icd10_codes: list[str]
    lines: list[InvoiceLineOut]
    payments: list[PaymentOut]
    total_cents: int
    paid_cents: int
    balance_cents: int
    medical_aid_estimate_cents: int
    patient_estimate_cents: int
    # Part of the balance a medical aid has been asked for and hasn't answered yet.
    awaiting_medical_aid_cents: int = 0
    # Part of the balance the practice still has to claim.
    to_send_medical_aid_cents: int = 0
    # "checked": the split comes from a benefit check. "not_checked": all of it is
    # claimed, and what the patient pays isn't known yet.
    estimate_basis: str = "not_checked"
    claim_status: str
    claim_note: str | None = None
    # Medical Schemes Act reg 6: a scheme may refuse a claim sent after the end of
    # the fourth month from the date of service.
    service_date: date
    claim_deadline: date
    created_at: datetime


class CashUpOut(BaseModel):
    date: date
    by_method: dict[str, int]
    total_cents: int
    payments: int
    invoices_approved: int
    billed_cents: int


class AgedDebtOut(BaseModel):
    current: int
    days_30: int
    days_60: int
    days_90_plus: int
    total: int


class StatementOut(BaseModel):
    invoices: list[InvoiceOut]
    # What the patient must pay now, without what is with the medical aid or still goes to it.
    balance_cents: int
    awaiting_medical_aid_cents: int = 0
    to_send_medical_aid_cents: int = 0


class DeviceIn(BaseModel):
    push_token: str = Field(min_length=10, max_length=200)
    platform: str = "unknown"


class PortalMessageOut(BaseModel):
    id: str
    patient_id: str
    patient_name: str
    title: str
    body: str
    # What it is about, e.g. {"type": "visit_summary"}, so the app can open the right screen.
    data: dict
    created_at: datetime


class PrintMessageOut(BaseModel):
    id: str
    patient_id: str
    patient_name: str
    title: str
    body: str
    created_at: datetime


class CodeRequestOut(BaseModel):
    detail: str
    # Only filled in development (SMS_PROVIDER=console), so the app can show
    # the code as a notification without a real SMS. Never set in production.
    dev_code: str | None = None


# --- scanned documents ---------------------------------------------------
class DocumentIn(BaseModel):
    kind: DocumentKind
    # The photo or PDF, base64-encoded (a "data:...;base64," prefix is fine).
    # JSON keeps uploads simple from the browser and the phone app alike.
    data_base64: str = Field(min_length=8)
    title: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)
    issued_on: date | None = None
    covers_from: date | None = None
    covers_to: date | None = None
    # Scanned by the doctor during this consultation.
    consultation_id: str | None = None


class PortalDocumentIn(DocumentIn):
    # A parent or caregiver can scan for a dependant.
    for_patient_id: str | None = None


class DocumentOut(ORM):
    id: str
    patient_id: str
    kind: DocumentKind
    title: str
    note: str
    issued_on: date | None
    covers_from: date | None
    covers_to: date | None
    content_type: str
    size_bytes: int
    uploaded_by_name: str
    added_by_patient: bool
    created_at: datetime
    consultation_id: str | None = None
    # False when this staff member's role may see that the document exists
    # but not open it (e.g. reception and scanned prescriptions).
    can_open: bool = True


class CardScanIn(BaseModel):
    data_base64: str = Field(min_length=8)
    side: str = Field(default="Front", max_length=20)
    # In the portal, a parent can scan a child's card.
    for_patient_id: str | None = None


class CardDetailsOut(BaseModel):
    """What could be read off a medical aid card. Anything unreadable is None.
    Nothing is saved to the patient until a person checks it and presses Save."""

    medical_aid_scheme: str | None = None
    medical_aid_plan: str | None = None
    medical_aid_number: str | None = None
    dependant_code: str | None = None
    member_name: str | None = None


class CardScanOut(BaseModel):
    document: DocumentOut
    details: CardDetailsOut | None = None
    # Shown to the person, e.g. "Check the details below" or why it couldn't read.
    message: str


class DocumentRemoveIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


# --- blood and radiology results -------------------------------------------
class LabValueIn(BaseModel):
    # A code from the catalogue (e.g. "hb"), or empty for a test not listed.
    code: str = ""
    name: str = Field(default="", max_length=100)
    value: float
    unit: str = Field(default="", max_length=30)
    # Leave out to use the catalogue's default range for the patient's sex.
    low: float | None = None
    high: float | None = None


class ResultIn(BaseModel):
    kind: ResultKind
    taken_on: date
    provider: str = Field(default="", max_length=100)
    reference: str = Field(default="", max_length=50)
    panel: str = Field(default="", max_length=100)
    values: list[LabValueIn] = []
    modality: str = Field(default="", max_length=50)
    body_region: str = Field(default="", max_length=50)
    laterality: str = Field(default="", max_length=20)
    radiologist: str = Field(default="", max_length=200)
    report: str = Field(default="", max_length=20000)
    impression: str = Field(default="", max_length=4000)
    finding: Literal["normal", "abnormal", "urgent"] | None = None
    comment: str = Field(default="", max_length=4000)
    # Optional scan or PDF of the lab or radiology report.
    data_base64: str | None = None


class ResultReleaseIn(BaseModel):
    patient_flag: Literal["normal", "no_action", "see_doctor"]
    patient_note: str = Field(default="", max_length=2000)


class ResultOut(ORM):
    id: str
    patient_id: str
    kind: ResultKind
    title: str
    taken_on: date
    provider: str
    reference: str
    panel: str
    values: list[dict]
    modality: str
    body_region: str
    laterality: str
    radiologist: str
    report: str
    impression: str
    finding: str
    comment: str
    document_id: str | None
    created_at: datetime
    reviewed_at: datetime | None
    reviewed_by_name: str = ""
    patient_name: str = ""
    released_at: datetime | None
    patient_flag: str | None
    patient_note: str


class PortalResultOut(BaseModel):
    """What a patient sees: no staff comment, only released results."""

    id: str
    patient_id: str
    patient_name: str
    kind: ResultKind
    title: str
    taken_on: date
    provider: str
    values: list[dict]
    impression: str
    report: str
    has_file: bool
    released_at: datetime
    patient_flag: str
    patient_flag_label: str
    patient_note: str


# --- end of visit -------------------------------------------------------
class FrontDeskVisitOut(BaseModel):
    consultation_id: str
    appointment_id: str | None
    patient_id: str
    patient_name: str
    doctor_name: str
    signed_at: datetime | None
    notes: str
    symptoms: str
    diagnoses: list[dict]
    procedures: list[dict]
    bill_to: str | None
    billing_note: str
    procedures_note: str
    sick_note_days: int | None
    follow_up: str
    medical_aid_scheme: str | None
    medical_aid_plan: str | None
    medical_aid_number: str | None
    dependant_code: str | None
    medical_aid_verified: bool
    invoice: "InvoiceOut | None"


class PortalVisitOut(BaseModel):
    id: str
    patient_id: str
    patient_name: str
    doctor_name: str
    seen_on: datetime
    summary: str
    diagnoses: list[str]
    prescriptions: list[dict]
    sick_note_days: int | None
    follow_up: str


class SelfCheckInOut(BaseModel):
    appointment: AppointmentOut
    queue_position: int
    estimated_wait_minutes: int


# --- patient sign-up ------------------------------------------------------
class SignupVerifyOut(BaseModel):
    # True when the number already has an account: the patient is just signed in.
    existing: bool
    access_token: str | None = None
    # Lets the phone finish creating the account (30 minutes, once).
    signup_token: str | None = None


class SignupCardImage(BaseModel):
    side: str = Field(default="Front", max_length=20)
    data_base64: str = Field(min_length=8)


class SignupIn(PersonChecks):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    date_of_birth: date
    sex: Literal["female", "male", "other"] | None = None
    id_number: str | None = Field(default=None, max_length=30)
    email: EmailStr | None = None
    contact_channel: Literal["app", "sms", "whatsapp", "email"] = "app"
    medical_aid_scheme: str | None = Field(default=None, max_length=100)
    medical_aid_plan: str | None = Field(default=None, max_length=100)
    medical_aid_number: str | None = Field(default=None, max_length=50)
    dependant_code: str | None = Field(default=None, max_length=5)
    main_member_name: str | None = Field(default=None, max_length=200)
    main_member_id_number: str | None = Field(default=None, max_length=30)
    allergies: list[str] = []
    chronic_conditions: list[str] = []
    proxy_name: str | None = Field(default=None, max_length=200)
    proxy_mobile: str | None = None
    proxy_relationship: str | None = Field(default=None, max_length=50)
    popia_consent: bool = False
    # Photos of the medical aid card taken during sign-up, saved to the new file.
    card_images: list[SignupCardImage] = Field(default=[], max_length=2)


class SignupCardOut(BaseModel):
    details: CardDetailsOut | None = None
    message: str


# --- tasks --------------------------------------------------------------
class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["general", "clinical"] = "general"
    detail: str = Field(default="", max_length=2000)
    assigned_role: Role | None = None
    assigned_to_id: str | None = None
    priority: Literal["urgent", "high", "normal", "low"] = "normal"
    due_at: datetime | None = None
    patient_id: str | None = None
    appointment_id: str | None = None
    # Made up by the screen for each new form, so a double tap adds one task.
    request_id: str | None = Field(default=None, max_length=60)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, v: str):
        if not v.strip():
            raise FormError("Say what needs to be done.")
        return v


class TaskAssignIn(BaseModel):
    assigned_to_id: str | None = None


class TaskOutcomeIn(BaseModel):
    outcome: str = Field(default="", max_length=300)


class TaskNoteIn(BaseModel):
    note: str = Field(min_length=1, max_length=1000)


class TaskOut(ORM):
    id: str
    kind: str
    kind_label: str = ""
    clinical: bool = False
    title: str
    detail: str
    status: str
    priority: str
    assigned_role: str
    assigned_to_id: str | None
    assigned_to_name: str = ""
    due_at: datetime | None
    overdue: bool = False
    needs_outcome: bool = False
    escalated_at: datetime | None
    patient_id: str | None
    patient_name: str = ""
    appointment_id: str | None
    invoice_id: str | None
    related_type: str | None
    related_id: str | None
    completion_criteria: str
    link: str | None
    created_at: datetime
    completed_at: datetime | None
    outcome: str | None


class TaskEventOut(ORM):
    action: str
    actor_name: str
    note: str
    at: datetime


class TaskDetailOut(TaskOut):
    events: list[TaskEventOut]


class TaskKindCount(BaseModel):
    kind: str
    label: str
    count: int


class TaskSummaryOut(BaseModel):
    total: int
    mine: int
    urgent: int
    overdue: int
    kinds: list[TaskKindCount]


class TaskPersonOut(ORM):
    id: str
    full_name: str
    role: Role


class ActivityOut(BaseModel):
    at: datetime
    what: str
    who: str
