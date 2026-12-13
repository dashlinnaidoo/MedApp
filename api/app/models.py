"""Database models.

Every practice-owned row carries ``practice_id`` so one deployment can serve
many independent practices without their data mixing (spec section 9,
"Separation of data between different practices"). In production, add
PostgreSQL row-level security on ``practice_id`` as a second line of defence.
"""

import enum
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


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
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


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

    medical_aid_scheme: Mapped[str | None] = mapped_column(String(100))
    medical_aid_plan: Mapped[str | None] = mapped_column(String(100))
    medical_aid_number: Mapped[str | None] = mapped_column(String(50))
    dependant_code: Mapped[str | None] = mapped_column(String(5))

    allergies: Mapped[list] = mapped_column(JSON, default=list)
    chronic_conditions: Mapped[list] = mapped_column(JSON, default=list)

    # True when reception captured the details for a patient (e.g. no phone).
    registered_by_staff: Mapped[bool] = mapped_column(Boolean, default=False)
    popia_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    appointments: Mapped[list["Appointment"]] = relationship(back_populates="patient")


class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(ForeignKey("practices.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    practitioner_id: Mapped[str | None] = mapped_column(ForeignKey("staff_users.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=15)
    consultation_type: Mapped[str] = mapped_column(String(100), default="General consultation")
    status: Mapped[AppointmentStatus] = mapped_column(
        Enum(AppointmentStatus), default=AppointmentStatus.booked
    )
    source: Mapped[BookingSource] = mapped_column(Enum(BookingSource))
    # Short code printed on appointment cards and sent by SMS, so patients
    # without a smartphone can check in at the kiosk or front desk.
    reference: Mapped[str] = mapped_column(String(8), index=True)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    patient: Mapped[Patient] = relationship(back_populates="appointments")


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
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class OutboundMessage(Base):
    """Every SMS / email / WhatsApp the system sends, for traceability."""

    __tablename__ = "outbound_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    practice_id: Mapped[str] = mapped_column(String(36), index=True)
    patient_id: Mapped[str] = mapped_column(String(36), index=True)
    channel: Mapped[ContactChannel] = mapped_column(Enum(ContactChannel))
    to: Mapped[str | None] = mapped_column(String(254))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PatientLoginCode(Base):
    """One-time SMS codes for patient sign-in (app and web portal)."""

    __tablename__ = "patient_login_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    code_hash: Mapped[str] = mapped_column(String(100))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
