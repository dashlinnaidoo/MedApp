"""Database models.

Every practice-owned row carries ``practice_id`` so one deployment can serve
many independent practices without their data mixing (spec section 9,
"Separation of data between different practices"). In production, add
PostgreSQL row-level security on ``practice_id`` as a second line of defence.
"""

import enum
import uuid
from datetime import date, datetime, time, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, deferred, mapped_column, relationship

from .db import Base, UTCDateTime


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Role(str, enum.Enum):
    doctor = "doctor"
    receptionist = "receptionist"
    nurse = "nurse"
    billing_admin = "billing_admin"
    practice_manager = "practice_manager"
    system_admin = "system_admin"


class ContactChannel(str, enum.Enum):
    """How a patient prefers to hear from the practice.

    ``app`` needs a smartphone. ``sms`` works on any basic cellphone.
    ``proxy`` sends messages to a caregiver or next of kin instead.
    ``in_person`` means the patient has no phone: the practice prints
    appointment cards and documents at the front desk.
    """

    app = "app"
    sms = "sms"
    email = "email"
    whatsapp = "whatsapp"
    proxy = "proxy"
    in_person = "in_person"


class AppointmentStatus(str, enum.Enum):
    booked = "booked"
    confirmed = "confirmed"
    checked_in = "checked_in"
    with_nurse = "with_nurse"
    # Vitals done; waiting for the doctor to call the patient in.
    ready_for_doctor = "ready_for_doctor"
    with_doctor = "with_doctor"
    completed = "completed"
    cancelled = "cancelled"
    no_show = "no_show"


class BookingSource(str, enum.Enum):
    patient_app = "patient_app"
    patient_web = "patient_web"
    reception = "reception"
    walk_in = "walk_in"
    phone_call = "phone_call"


class Practice(Base):
    __tablename__ = "practices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    # Board of Healthcare Funders practice number, needed for medical aid claims.
    bhf_practice_number: Mapped[str | None] = mapped_column(String(20))
    # Printed on prescriptions, medical certificates and invoices.
    address: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(254))
    # Only once registered for VAT (compulsory above R2.3 million turnover a year).
    vat_number: Mapped[str | None] = mapped_column(String(20))
    # What patients can ask about without phoning.
    opening_hours: Mapped[str | None] = mapped_column(Text)
    directions: Mapped[str | None] = mapped_column(Text)
    emergency_note: Mapped[str | None] = mapped_column(Text)
    # Messages the manager can turn off. Empty means on.
    send_follow_up_invites: Mapped[bool | None] = mapped_column(Boolean)
    send_missed_visit_messages: Mapped[bool | None] = mapped_column(Boolean)
    send_account_reminders: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class StaffUser(Base):
    __tablename__ = "staff_users"
    __table_args__ = (UniqueConstraint("email"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    email: Mapped[str] = mapped_column(String(254))
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(Enum(Role))
    password_hash: Mapped[str] = mapped_column(String(100))
    mfa_secret: Mapped[str | None] = mapped_column(String(64))
    # Being set up. It becomes mfa_secret once a first code from it is right.
    mfa_pending_secret: Mapped[str | None] = mapped_column(String(64))
    # HPCSA (or SANC for nurses) registration number and qualification. Prescriptions
    # (Medicines Act reg 33) and medical certificates (HPCSA rule 16) must show both.
    hpcsa_number: Mapped[str | None] = mapped_column(String(20))
    qualification: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Public holidays are closed for booking unless the doctor chooses to work them.
    works_public_holidays: Mapped[bool | None] = mapped_column(Boolean, default=False)


class Patient(Base):
    __tablename__ = "patients"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    date_of_birth: Mapped[date] = mapped_column(Date)
    # SA ID or passport number. Used with date of birth for kiosk check-in.
    id_number: Mapped[str | None] = mapped_column(String(30), index=True)
    mobile_number: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(254))
    address: Mapped[str | None] = mapped_column(Text)

    contact_channel: Mapped[ContactChannel] = mapped_column(
        Enum(ContactChannel), default=ContactChannel.sms
    )
    # Caregiver / next of kin who receives messages when channel is "proxy",
    # and who is the emergency contact otherwise.
    proxy_name: Mapped[str | None] = mapped_column(String(200))
    proxy_mobile: Mapped[str | None] = mapped_column(String(20))
    proxy_relationship: Mapped[str | None] = mapped_column(String(50))

    # The main member for dependants (children, elderly parents).
    guardian_patient_id: Mapped[str | None] = mapped_column(ForeignKey("patients.id"))

    # "female", "male" or "other". Used for sex-specific lab reference ranges.
    sex: Mapped[str | None] = mapped_column(String(10))
    medical_aid_scheme: Mapped[str | None] = mapped_column(String(100))
    medical_aid_plan: Mapped[str | None] = mapped_column(String(100))
    medical_aid_number: Mapped[str | None] = mapped_column(String(50))
    dependant_code: Mapped[str | None] = mapped_column(String(5))
    # When the patient is a dependant on someone else's medical aid (e.g. a spouse).
    main_member_name: Mapped[str | None] = mapped_column(String(200))
    main_member_id_number: Mapped[str | None] = mapped_column(String(30))
    # Reception checks the medical aid details against the card photo before
    # the visit. Changing any medical aid detail clears this again.
    medical_aid_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    medical_aid_verified_by: Mapped[str | None] = mapped_column(String(200))
    medical_aid_valid_until: Mapped[date | None] = mapped_column(Date)

    allergies: Mapped[list] = mapped_column(JSON, default=list)
    chronic_conditions: Mapped[list] = mapped_column(JSON, default=list)

    # True when reception captured the details for a patient (e.g. no phone).
    registered_by_staff: Mapped[bool] = mapped_column(Boolean, default=False)
    popia_consent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

    appointments: Mapped[list["Appointment"]] = relationship(back_populates="patient")


class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    practitioner_id: Mapped[str | None] = mapped_column(ForeignKey("staff_users.id"))
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=15)
    consultation_type: Mapped[str] = mapped_column(String(100), default="General consultation")
    status: Mapped[AppointmentStatus] = mapped_column(
        Enum(AppointmentStatus), default=AppointmentStatus.booked
    )
    source: Mapped[BookingSource] = mapped_column(Enum(BookingSource))
    # Short code printed on appointment cards and sent by SMS, so patients
    # without a smartphone can check in at the kiosk or front desk.
    reference: Mapped[str] = mapped_column(String(8), index=True)
    checked_in_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # Day-before reminder. The week-before reminder has its own column.
    reminder_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    reminder_week_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # When a nurse or doctor last called the patient from the waiting room.
    called_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    called_to: Mapped[str | None] = mapped_column(String(20))  # "nurse" or "doctor"
    called_by_name: Mapped[str | None] = mapped_column(String(200))
    called_room: Mapped[str | None] = mapped_column(String(50))
    # When each step of the visit happened, for waiting times.
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    with_nurse_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    ready_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    with_doctor_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    delay_notified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    missed_message_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # The booking this one replaced.
    rescheduled_from_id: Mapped[str | None] = mapped_column(String(36))
    # What the nurse should have ready, e.g. "Fasting glucose".
    nurse_prep: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

    patient: Mapped[Patient] = relationship(back_populates="appointments")
    practitioner: Mapped["StaffUser | None"] = relationship()

    @property
    def practitioner_name(self) -> str:
        return self.practitioner.full_name if self.practitioner else ""

    @property
    def patient_name(self) -> str:
        return f"{self.patient.first_name} {self.patient.last_name}"

    @property
    def medical_aid_verified(self) -> bool:
        return self.patient.medical_aid_verified_at is not None

    @property
    def has_medical_aid(self) -> bool:
        return bool(self.patient.medical_aid_number)

    @property
    def calendar_path(self) -> str:
        from .calendar import calendar_path

        return calendar_path(self.id)


class AuditLog(Base):
    """Append-only record of who viewed or changed what (spec section 9)."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    practice_id: Mapped[str] = mapped_column(String(36), index=True)
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(50))
    entity: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[str] = mapped_column(String(36))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class OutboundMessage(Base):
    """Every message the system sends, for traceability. Patients read theirs
    again under "Messages" in the app and on the patient website."""

    __tablename__ = "outbound_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(String(36), index=True)
    patient_id: Mapped[str] = mapped_column(String(36), index=True)
    channel: Mapped[ContactChannel] = mapped_column(Enum(ContactChannel))
    to: Mapped[str | None] = mapped_column(String(254))
    title: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    # What the message is about, so tapping it can open the right screen.
    data: Mapped[dict | None] = mapped_column(JSON)
    # queued, sent, print_at_reception, printed
    status: Mapped[str] = mapped_column(String(20), default="queued")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class PatientLoginCode(Base):
    """One-time SMS codes for patient sign-in (app and web portal)."""

    __tablename__ = "patient_login_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    code_hash: Mapped[str] = mapped_column(String(100))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class SignupCode(Base):
    """One-time code that proves a new patient owns their cellphone number
    before they create an account on the phone app or patient website."""

    __tablename__ = "signup_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    mobile_number: Mapped[str] = mapped_column(String(20), index=True)
    code_hash: Mapped[str] = mapped_column(String(100))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # Set when the account is created, so one confirmed code makes one account.
    patient_id: Mapped[str | None] = mapped_column(ForeignKey("patients.id"))


# --- Phase 1 completion: calendars, consultations, billing ---------------


class PractitionerSchedule(Base):
    """Weekly working hours for a practitioner, used to offer open slots."""

    __tablename__ = "practitioner_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    practitioner_id: Mapped[str] = mapped_column(ForeignKey("staff_users.id"), index=True)
    weekday: Mapped[int] = mapped_column(Integer)  # 0 = Monday
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    slot_minutes: Mapped[int] = mapped_column(Integer, default=15)


class DayOff(Base):
    """Days a doctor is away, or, without a ``practitioner_id``, days the whole
    practice is closed. Both dates are included."""

    __tablename__ = "days_off"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    practitioner_id: Mapped[str | None] = mapped_column(ForeignKey("staff_users.id"), index=True)
    first_day: Mapped[date] = mapped_column(Date)
    last_day: Mapped[date] = mapped_column(Date)
    # For staff only: patients just see that the doctor is away.
    reason: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class ConsultationStatus(str, enum.Enum):
    draft = "draft"
    signed = "signed"


class Consultation(Base):
    """A clinical encounter. The current content lives here; every save also
    writes a ConsultationVersion so amendments stay traceable (spec 4.4)."""

    __tablename__ = "consultations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    appointment_id: Mapped[str | None] = mapped_column(ForeignKey("appointments.id"))
    practitioner_id: Mapped[str | None] = mapped_column(ForeignKey("staff_users.id"))
    status: Mapped[ConsultationStatus] = mapped_column(
        Enum(ConsultationStatus), default=ConsultationStatus.draft
    )
    vitals: Mapped[dict] = mapped_column(JSON, default=dict)
    symptoms: Mapped[str] = mapped_column(Text, default="")
    examination: Mapped[str] = mapped_column(Text, default="")
    diagnoses: Mapped[list] = mapped_column(JSON, default=list)  # [{code, description}]
    procedures: Mapped[list] = mapped_column(JSON, default=list)  # [{code, description, quantity}]
    treatment_plan: Mapped[str] = mapped_column(Text, default="")
    prescriptions: Mapped[list] = mapped_column(JSON, default=list)  # [{medicine, dose, instructions}]
    follow_up: Mapped[str] = mapped_column(Text, default="")
    follow_up_due: Mapped[date | None] = mapped_column(Date)
    follow_up_invited_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    sick_note_days: Mapped[int | None] = mapped_column(Integer)
    # First day the patient is booked off. Empty means the day of the consult.
    sick_note_from: Mapped[date | None] = mapped_column(Date)
    # HPCSA rule 16: say whether the patient is totally unfit or fit for lighter duty,
    # and only describe the illness when the patient agrees.
    sick_note_fitness: Mapped[str | None] = mapped_column(String(20), default="unfit")
    sick_note_show_diagnosis: Mapped[bool | None] = mapped_column(Boolean, default=False)
    # The doctor's own notes about the visit, read by reception for billing.
    notes: Mapped[str | None] = mapped_column(Text, default="")
    # What the patient receives after sign-off, in plain language.
    patient_summary: Mapped[str | None] = mapped_column(Text, default="")
    # How the doctor wants the visit billed: "medical_aid", "private" (patient
    # pays) or "no_charge", plus anything reception should know.
    bill_to: Mapped[str | None] = mapped_column(String(20))
    billing_note: Mapped[str | None] = mapped_column(Text, default="")
    # The procedures done, typed by the doctor for reception to bill.
    procedures_note: Mapped[str | None] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    signed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    signed_by: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

    practitioner: Mapped["StaffUser | None"] = relationship()

    @property
    def practitioner_name(self) -> str:
        return self.practitioner.full_name if self.practitioner else ""

    @property
    def practitioner_hpcsa_number(self) -> str | None:
        return self.practitioner.hpcsa_number if self.practitioner else None

    @property
    def practitioner_qualification(self) -> str | None:
        return self.practitioner.qualification if self.practitioner else None


class ConsultationVersion(Base):
    __tablename__ = "consultation_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    consultation_id: Mapped[str] = mapped_column(ForeignKey("consultations.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)
    edited_by: Mapped[str] = mapped_column(String(36))
    reason: Mapped[str | None] = mapped_column(Text)
    edited_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class Tariff(Base):
    """Practice price list (procedure / consultation codes and amounts)."""

    __tablename__ = "tariffs"
    __table_args__ = (UniqueConstraint("practice_id", "code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(String(200))
    amount_cents: Mapped[int] = mapped_column(Integer)
    # Patients see this price before they book.
    show_to_patients: Mapped[bool | None] = mapped_column(Boolean, default=False)


class InvoiceStatus(str, enum.Enum):
    draft = "draft"          # generated from the consultation, awaiting approval
    approved = "approved"    # final; can be paid and (later) claimed
    void = "void"


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    # The main member responsible for the account (guardian for dependants).
    account_holder_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    consultation_id: Mapped[str | None] = mapped_column(ForeignKey("consultations.id"), unique=True)
    number: Mapped[str] = mapped_column(String(20), index=True)
    status: Mapped[InvoiceStatus] = mapped_column(Enum(InvoiceStatus), default=InvoiceStatus.draft)
    icd10_codes: Mapped[list] = mapped_column(JSON, default=list)
    # Expected split. The medical aid share is an estimate until a claim is
    # settled (spec 4.3: estimate vs. confirmed outcome must be distinct).
    medical_aid_estimate_cents: Mapped[int] = mapped_column(Integer, default=0)
    claim_status: Mapped[str] = mapped_column(String(20), default="not_submitted")
    # e.g. the reason a medical aid rejected the claim, so it can be followed up.
    claim_note: Mapped[str | None] = mapped_column(String(300))
    approved_by: Mapped[str | None] = mapped_column(String(36))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_reminder_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

    lines: Mapped[list["InvoiceLine"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceLine.id"
    )
    payments: Mapped[list["Payment"]] = relationship(back_populates="invoice", order_by="Payment.id")


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_cents: Mapped[int] = mapped_column(Integer)

    invoice: Mapped[Invoice] = relationship(back_populates="lines")


class PaymentMethod(str, enum.Enum):
    cash = "cash"
    card = "card"
    eft = "eft"
    online = "online"
    medical_aid = "medical_aid"
    credit_note = "credit_note"


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    amount_cents: Mapped[int] = mapped_column(Integer)
    method: Mapped[PaymentMethod] = mapped_column(Enum(PaymentMethod))
    reference: Mapped[str | None] = mapped_column(String(100))
    received_by: Mapped[str] = mapped_column(String(100))
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

    invoice: Mapped[Invoice] = relationship(back_populates="payments")


class PatientDevice(Base):
    """A patient's phone, registered for push notifications after they sign in
    to the app. Sign-in codes go here first, with SMS as the fallback."""

    __tablename__ = "patient_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    push_token: Mapped[str] = mapped_column(String(200), unique=True)
    platform: Mapped[str] = mapped_column(String(20), default="unknown")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class DocumentKind(str, enum.Enum):
    """Paper documents the practice scans into a patient's file."""

    medical_aid_card = "medical_aid_card"
    prescription = "prescription"
    sick_note = "sick_note"
    # The paper or PDF report behind a blood or radiology result. Patients
    # only see these through the result, once the doctor has released it.
    lab_report = "lab_report"
    radiology_report = "radiology_report"


class PatientDocument(Base):
    """A scanned or photographed document: a medical aid card, a prescription
    (e.g. from a specialist or another doctor) or a sick note, so a copy can be
    given to the patient or their employer later.

    Documents are never hard-deleted. Removing one hides it and records who
    removed it and why, because it may form part of the medical record.
    """

    __tablename__ = "patient_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    kind: Mapped[DocumentKind] = mapped_column(Enum(DocumentKind))
    # e.g. "Front", "Back", "Dr Mokoena (cardiologist)".
    title: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    # Date printed on the document, and for sick notes the days it covers.
    issued_on: Mapped[date | None] = mapped_column(Date)
    covers_from: Mapped[date | None] = mapped_column(Date)
    covers_to: Mapped[date | None] = mapped_column(Date)
    # Set when the doctor scanned the paper during a consultation.
    consultation_id: Mapped[str | None] = mapped_column(ForeignKey("consultations.id"), index=True)

    content_type: Mapped[str] = mapped_column(String(50))
    size_bytes: Mapped[int] = mapped_column(Integer)
    # Kept out of normal queries so listing documents doesn't load the files.
    # In production with many scans, move these bytes to encrypted object
    # storage in a South African region and keep only the key here.
    content: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))

    # "staff:<id>" or "patient:<id>", plus a readable name for the list.
    uploaded_by: Mapped[str] = mapped_column(String(100))
    uploaded_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    removed_by: Mapped[str | None] = mapped_column(String(100))
    removed_reason: Mapped[str | None] = mapped_column(Text)

    @property
    def added_by_patient(self) -> bool:
        return self.uploaded_by.startswith("patient:")


class ResultKind(str, enum.Enum):
    lab = "lab"
    radiology = "radiology"


class PatientResult(Base):
    """A blood (lab) result or a radiology report in the patient's file.

    Lab results hold one row per analyte in ``values``:
    ``[{code, name, value, unit, low, high, flag}]``, with the flag worked out
    from the saved reference range. Radiology results hold the modality, body
    region, the radiologist's report and the impression.

    Patients only see a result after a doctor has reviewed it and released it
    with a plain-language message, so nobody reads an alarming value alone.
    """

    __tablename__ = "patient_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    kind: Mapped[ResultKind] = mapped_column(Enum(ResultKind))
    # Date the blood was taken or the scan was done.
    taken_on: Mapped[date] = mapped_column(Date)
    # Lab or radiology practice, and its reference number.
    provider: Mapped[str] = mapped_column(String(100), default="")
    reference: Mapped[str] = mapped_column(String(50), default="")

    # Lab
    panel: Mapped[str] = mapped_column(String(100), default="")
    values: Mapped[list] = mapped_column(JSON, default=list)

    # Radiology
    modality: Mapped[str] = mapped_column(String(50), default="")
    body_region: Mapped[str] = mapped_column(String(50), default="")
    laterality: Mapped[str] = mapped_column(String(20), default="")
    radiologist: Mapped[str] = mapped_column(String(200), default="")
    report: Mapped[str] = mapped_column(Text, default="")
    impression: Mapped[str] = mapped_column(Text, default="")

    # normal / abnormal / urgent. Worked out from the values for lab results.
    finding: Mapped[str] = mapped_column(String(20), default="normal")
    # Staff-only clinical comment.
    comment: Mapped[str] = mapped_column(Text, default="")
    document_id: Mapped[str | None] = mapped_column(ForeignKey("patient_documents.id"))

    entered_by: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    reviewed_by: Mapped[str | None] = mapped_column(String(36))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    # What the patient sees once released.
    released_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    patient_flag: Mapped[str | None] = mapped_column(String(20))
    patient_note: Mapped[str] = mapped_column(Text, default="")

    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    removed_reason: Mapped[str | None] = mapped_column(Text)

    @property
    def title(self) -> str:
        if self.kind == ResultKind.lab:
            return self.panel or "Blood test"
        side = "" if self.laterality in ("", "Not applicable") else f" ({self.laterality.lower()})"
        return f"{self.modality} {self.body_region.lower()}{side}".strip() or "Radiology report"


# --- First release: work queue, messages, claims and visit preparation ----

class Task(Base):
    """One piece of work for the practice. Open and close these through ``app.tasks``."""

    __tablename__ = "tasks"
    __table_args__ = (
        # Two servers can't both open the same piece of work.
        Index("uq_tasks_open_dedupe_key", "practice_id", "dedupe_key", unique=True,
              sqlite_where=text("status IN ('open', 'in_progress')"),
              postgresql_where=text("status IN ('open', 'in_progress')")),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str] = mapped_column(Text, default="")
    # open, in_progress, done, cancelled
    status: Mapped[str] = mapped_column(String(20), default="open")
    # urgent, high, normal, low
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    assigned_role: Mapped[str] = mapped_column(String(30))
    assigned_to_id: Mapped[str | None] = mapped_column(ForeignKey("staff_users.id"), index=True)
    escalate_to_role: Mapped[str] = mapped_column(String(30), default="practice_manager")
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    escalated_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    patient_id: Mapped[str | None] = mapped_column(ForeignKey("patients.id"), index=True)
    appointment_id: Mapped[str | None] = mapped_column(ForeignKey("appointments.id"), index=True)
    invoice_id: Mapped[str | None] = mapped_column(ForeignKey("invoices.id"))
    related_type: Mapped[str | None] = mapped_column(String(40))
    related_id: Mapped[str | None] = mapped_column(String(36))
    dedupe_key: Mapped[str | None] = mapped_column(String(150), index=True)
    completion_criteria: Mapped[str] = mapped_column(String(300), default="")
    # The staff website page where the work is done.
    link: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[str] = mapped_column(String(100), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    completed_by: Mapped[str | None] = mapped_column(String(100))
    outcome: Mapped[str | None] = mapped_column(String(300))

class TaskEvent(Base):
    """What happened to a task, and who did it."""

    __tablename__ = "task_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    action: Mapped[str] = mapped_column(String(30))
    actor: Mapped[str] = mapped_column(String(100))
    actor_name: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class StaffDevice(Base):
    """A staff member's phone, registered for push notifications at sign-in."""

    __tablename__ = "staff_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    staff_id: Mapped[str] = mapped_column(ForeignKey("staff_users.id"), index=True)
    push_token: Mapped[str] = mapped_column(String(200), unique=True)
    platform: Mapped[str] = mapped_column(String(20), default="unknown")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class JobRun(Base):
    """The last run of each timed job. Claiming this row is what stops two
    servers from both running it."""

    __tablename__ = "job_runs"

    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    last_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_error: Mapped[str | None] = mapped_column(Text)

class Conversation(Base):
    """Messages between a patient and the practice about one topic."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    topic: Mapped[str] = mapped_column(String(40))
    subject: Mapped[str] = mapped_column(String(200), default="")
    # open, closed
    status: Mapped[str] = mapped_column(String(20), default="open")
    needs_staff: Mapped[bool] = mapped_column(Boolean, default=False)
    assigned_to_id: Mapped[str | None] = mapped_column(ForeignKey("staff_users.id"))
    last_message_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    staff_read_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    patient_read_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class ConversationMessage(Base):
    """One message in a conversation."""

    __tablename__ = "conversation_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    # patient, staff, assistant, practice
    sender: Mapped[str] = mapped_column(String(20))
    sender_name: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(Text)
    # The patient website or app screen to open, e.g. "statement".
    action: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class Claim(Base):
    """A medical aid claim, which the practice sends to the scheme itself."""

    __tablename__ = "claims"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), unique=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    scheme: Mapped[str] = mapped_column(String(100))
    member_number: Mapped[str] = mapped_column(String(50))
    # ready, needs_correction, submitted, pending, accepted, rejected, part_paid, paid, closed
    status: Mapped[str] = mapped_column(String(20), default="ready")
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    submitted_via: Mapped[str | None] = mapped_column(String(40))
    scheme_reference: Mapped[str | None] = mapped_column(String(100))
    responded_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    claimed_cents: Mapped[int] = mapped_column(Integer, default=0)
    approved_cents: Mapped[int | None] = mapped_column(Integer)
    rejection_category: Mapped[str | None] = mapped_column(String(40))
    rejection_reason: Mapped[str | None] = mapped_column(String(300))
    follow_up_on: Mapped[date | None] = mapped_column(Date)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("staff_users.id"))
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class ClaimEvent(Base):
    """Everything that happened to a claim, in order."""

    __tablename__ = "claim_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    event: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))
    reference: Mapped[str | None] = mapped_column(String(100))
    amount_cents: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")
    actor: Mapped[str] = mapped_column(String(100))
    actor_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class BenefitCheck(Base):
    """What the scheme told staff about a member's cover on one day."""

    __tablename__ = "benefit_checks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    appointment_id: Mapped[str | None] = mapped_column(ForeignKey("appointments.id"))
    # active, suspended, ended, unknown
    membership_status: Mapped[str] = mapped_column(String(20), default="unknown")
    valid_until: Mapped[date | None] = mapped_column(Date)
    benefits: Mapped[str] = mapped_column(Text, default="")
    covers_cents: Mapped[int | None] = mapped_column(Integer)
    copay_cents: Mapped[int | None] = mapped_column(Integer)
    authorisation_required: Mapped[bool] = mapped_column(Boolean, default=False)
    authorisation_number: Mapped[str | None] = mapped_column(String(60))
    checked_via: Mapped[str] = mapped_column(String(40), default="")
    reference: Mapped[str | None] = mapped_column(String(100))
    checked_by_name: Mapped[str] = mapped_column(String(200), default="")
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class SchemeRule(Base):
    """How this practice claims from one scheme, and what it asks for."""

    __tablename__ = "scheme_rules"
    __table_args__ = (UniqueConstraint("practice_id", "scheme"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    scheme: Mapped[str] = mapped_column(String(100))
    required_documents: Mapped[list] = mapped_column(JSON, default=list)
    how_to_claim: Mapped[str] = mapped_column(Text, default="")
    authorisation_note: Mapped[str] = mapped_column(Text, default="")

class VisitPrep(Base):
    """What a patient has finished before a visit."""

    __tablename__ = "visit_preps"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    appointment_id: Mapped[str] = mapped_column(ForeignKey("appointments.id"), unique=True)
    token_hash: Mapped[str | None] = mapped_column(String(100), index=True)
    link_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    details_confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    forms_completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    consent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    cost_shown: Mapped[dict | None] = mapped_column(JSON)
    cost_accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # Wrong dates of birth typed on the link.
    attempts: Mapped[int | None] = mapped_column(Integer, default=0)

class PracticeForm(Base):
    """A form the practice asks patients to fill in."""

    __tablename__ = "practice_forms"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    intro: Mapped[str] = mapped_column(Text, default="")
    questions: Mapped[list] = mapped_column(JSON, default=list)
    # new (new patients only) or all
    applies_to: Mapped[str] = mapped_column(String(20), default="all")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)

class FormResponse(Base):
    """A patient's answers, with the version of the form they saw."""

    __tablename__ = "form_responses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    form_id: Mapped[str] = mapped_column(ForeignKey("practice_forms.id"), index=True)
    form_version: Mapped[int] = mapped_column(Integer, default=1)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    appointment_id: Mapped[str | None] = mapped_column(ForeignKey("appointments.id"))
    answers: Mapped[dict] = mapped_column(JSON, default=dict)
    # The form as it was answered: title, intro, questions, and whether it was on paper.
    form_snapshot: Mapped[dict | None] = mapped_column(JSON)
    signed_name: Mapped[str] = mapped_column(String(200), default="")
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class WaitlistEntry(Base):
    """A patient who wants an earlier time than they could book."""

    __tablename__ = "waitlist_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    practitioner_id: Mapped[str | None] = mapped_column(ForeignKey("staff_users.id"))
    from_day: Mapped[date] = mapped_column(Date)
    to_day: Mapped[date] = mapped_column(Date)
    # any, morning, afternoon
    part_of_day: Mapped[str] = mapped_column(String(20), default="any")
    visit_type: Mapped[str] = mapped_column(String(100), default="")
    # waiting, offered, booked, cancelled, expired
    status: Mapped[str] = mapped_column(String(20), default="waiting")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class WaitlistOffer(Base):
    """An opened time offered to one waiting patient."""

    __tablename__ = "waitlist_offers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    entry_id: Mapped[str] = mapped_column(ForeignKey("waitlist_entries.id"), index=True)
    practitioner_id: Mapped[str] = mapped_column(ForeignKey("staff_users.id"))
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime())
    duration_minutes: Mapped[int] = mapped_column(Integer, default=15)
    # open, accepted, declined, expired
    status: Mapped[str] = mapped_column(String(20), default="open")
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class VisitType(Base):
    """A kind of visit and how long it takes."""

    __tablename__ = "visit_types"
    __table_args__ = (UniqueConstraint("practice_id", "name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    minutes: Mapped[int] = mapped_column(Integer, default=15)
    online: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    tariff_code: Mapped[str | None] = mapped_column(String(20))
    order: Mapped[int] = mapped_column(Integer, default=0)

class UrgentSlot(Base):
    """Time a doctor keeps free each week for urgent visits."""

    __tablename__ = "urgent_slots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    practitioner_id: Mapped[str] = mapped_column(ForeignKey("staff_users.id"), index=True)
    # 0 = Monday
    weekday: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[time] = mapped_column(Time)
    minutes: Mapped[int] = mapped_column(Integer, default=15)

class Referral(Base):
    """A referral to another doctor or service."""

    __tablename__ = "referrals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    consultation_id: Mapped[str | None] = mapped_column(ForeignKey("consultations.id"))
    practitioner_id: Mapped[str] = mapped_column(ForeignKey("staff_users.id"))
    to_name: Mapped[str] = mapped_column(String(200))
    to_speciality: Mapped[str] = mapped_column(String(100), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    letter: Mapped[str] = mapped_column(Text, default="")
    # draft, issued, seen, closed
    status: Mapped[str] = mapped_column(String(20), default="draft")
    issued_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    follow_up_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class RepeatRequest(Base):
    """A patient asking for more of a medicine a doctor prescribed."""

    __tablename__ = "repeat_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    # The patient or parent who asked.
    requested_by_id: Mapped[str] = mapped_column(ForeignKey("patients.id"))
    consultation_id: Mapped[str] = mapped_column(ForeignKey("consultations.id"))
    prescription: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(Text, default="")
    # requested, approved, declined, visit (the doctor wants to see the patient first)
    status: Mapped[str] = mapped_column(String(20), default="requested")
    decided_by: Mapped[str | None] = mapped_column(String(36))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    decision_note: Mapped[str] = mapped_column(Text, default="")
    # The signed prescription an approval created.
    new_consultation_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

class ExpectedResult(Base):
    """A test the doctor asked for, so a result that never arrives is noticed."""

    __tablename__ = "expected_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    consultation_id: Mapped[str | None] = mapped_column(ForeignKey("consultations.id"))
    # lab, radiology
    kind: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(String(200), default="")
    due_on: Mapped[date] = mapped_column(Date)
    # waiting, received, cancelled
    status: Mapped[str] = mapped_column(String(20), default="waiting")
    result_id: Mapped[str | None] = mapped_column(ForeignKey("patient_results.id"))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class Attempt(Base):
    """One try at a password, a code or a check-in (see ``limits``). There is no
    practice yet at that point, and the key is a fingerprint, not a name."""

    __tablename__ = "attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(200), index=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime())


class DocumentLink(Base):
    """Opens one document in the phone's browser, once, for a few minutes."""

    __tablename__ = "document_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    # Who asked for it. What they may see is checked again when it opens.
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"))
    # invoice, prescription, certificate, receipt
    kind: Mapped[str] = mapped_column(String(20))
    # The visit, or for a receipt the payment.
    document_id: Mapped[str] = mapped_column(String(36))
    token_hash: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class OpenedTime(Base):
    """A time that opened at night, offered to the waiting list in the morning."""

    __tablename__ = "opened_times"
    __table_args__ = (UniqueConstraint("practitioner_id", "starts_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    practitioner_id: Mapped[str] = mapped_column(ForeignKey("staff_users.id"))
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime())
    minutes: Mapped[int] = mapped_column(Integer, default=15)
    # The patient who gave the time up.
    not_to: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
