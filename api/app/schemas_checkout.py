"""What patients and staff see after a visit: checkout, documents, repeats, expected results."""

from datetime import date, datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .claim_schemas import ReceiptOut, ReceiptPracticeOut
from .scheduling import local_day
from .schemas import ORM, FormError, InvoiceLineOut


class BookAgainOut(BaseModel):
    """What to fill in when the patient books from here."""

    patient_id: str
    practitioner_id: str | None
    visit_type: str | None
    day: date | None


class BillOut(BaseModel):
    # being_prepared, ready, no_charge, cancelled, other_account
    state: str
    number: str = ""
    total_cents: int = 0
    # Approved, but the practice hasn't sent the claim yet.
    to_send_cents: int = 0
    with_medical_aid_cents: int = 0
    paid_cents: int = 0
    owed_cents: int = 0
    claim_status: str = ""


class MedicineOut(BaseModel):
    medicine: str
    line: str
    instructions: str
    repeats: int


class CheckoutDocumentOut(BaseModel):
    # invoice, prescription, certificate, receipt, or scan (a paper the practice scanned at this visit)
    kind: str
    # The visit; the payment for a receipt; the document for a scan.
    id: str
    title: str


class FollowUpOut(BaseModel):
    text: str
    due: date | None
    booked_for: datetime | None
    # Empty when there is nothing to book.
    book: BookAgainOut | None


class CheckoutOut(BaseModel):
    id: str
    # visit, or repeat (a repeat prescription, without a visit)
    kind: str
    patient_id: str
    patient_name: str
    doctor_name: str
    seen_on: datetime
    # When the doctor last changed something the patient sees.
    updated_at: datetime | None
    summary: str
    medicines: list[MedicineOut]
    documents: list[CheckoutDocumentOut]
    follow_up: FollowUpOut | None
    bill: BillOut


# --- documents ----------------------------------------------------------------

DocumentKindName = Literal["invoice", "prescription", "certificate", "receipt"]


class DocumentLinkIn(BaseModel):
    kind: DocumentKindName
    id: str


class DocumentLinkOut(BaseModel):
    # On the practice website. The part after # isn't sent to the web server.
    path: str
    expires_at: datetime


class DocumentOpenIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class DocumentPatientOut(ORM):
    first_name: str
    last_name: str
    date_of_birth: date
    id_number: str | None
    sex: str | None
    address: str | None


class PrescriptionOut(BaseModel):
    lines: list[dict]
    allergies: list[str]
    # Printed by the patient, so a pharmacy can see it isn't the original.
    is_copy: bool = True


class CertificateOut(BaseModel):
    """HPCSA ethical rule 16."""

    examined_at: datetime
    fitness: str
    days: int
    first_day: date
    last_day: date
    # Only when the patient agreed. Otherwise the server doesn't send it at all.
    illness: str | None


class PatientInvoiceOut(BaseModel):
    number: str
    account_holder_name: str
    medical_aid: str
    service_date: date
    icd10_codes: list[str]
    lines: list[InvoiceLineOut]
    total_cents: int
    paid_cents: int
    to_send_cents: int
    with_medical_aid_cents: int
    owed_cents: int


class VisitDocumentOut(BaseModel):
    kind: DocumentKindName
    practice: ReceiptPracticeOut
    patient: DocumentPatientOut
    doctor_name: str
    doctor_qualification: str | None
    doctor_hpcsa_number: str | None
    issued_on: datetime
    prescription: PrescriptionOut | None = None
    certificate: CertificateOut | None = None
    invoice: PatientInvoiceOut | None = None


class OpenedDocumentOut(BaseModel):
    """One of the two, depending on what the link was for."""

    document: VisitDocumentOut | None = None
    receipt: ReceiptOut | None = None


# --- repeat prescriptions -------------------------------------------------------


class RepeatMedicineOut(BaseModel):
    visit_id: str
    patient_id: str
    patient_name: str
    medicine: str
    line: str
    doctor_name: str
    prescribed_on: datetime
    repeats_left: int
    # A request is waiting for the doctor.
    asked: bool


class MyRepeatOut(BaseModel):
    id: str
    patient_name: str
    medicine: str
    asked_at: datetime
    # requested, approved, declined, visit
    status: str
    # From the doctor.
    message: str
    decided_at: datetime | None
    # The visit it came from, and the new prescription.
    visit_id: str
    new_visit_id: str | None


class MyRepeatsOut(BaseModel):
    medicines: list[RepeatMedicineOut]
    requests: list[MyRepeatOut]


class RepeatIn(BaseModel):
    visit_id: str
    medicine: str = Field(min_length=1, max_length=300)
    note: str = Field(default="", max_length=500)


class PastVisitOut(BaseModel):
    seen_on: datetime
    doctor_name: str
    diagnoses: list[str]
    medicines: list[str]
    repeat: bool


class RepeatOut(BaseModel):
    """A request as the doctor sees it."""

    id: str
    status: str
    patient_id: str
    patient_name: str
    date_of_birth: date
    asked_by_name: str
    asked_at: datetime
    note: str
    line: str
    instructions: str
    prescribed_on: datetime
    prescribed_by: str
    repeats_left: int
    warnings: list[str]
    allergies: list[str]
    chronic_conditions: list[str]
    history: list[PastVisitOut]
    decided_by_name: str
    decided_at: datetime | None
    message: str
    new_visit_id: str | None


class RepeatApproveIn(BaseModel):
    # The doctor has read the warnings.
    confirm: bool = False


class RepeatVisitIn(BaseModel):
    message: str = Field(default="", max_length=500)


class RepeatDeclineIn(BaseModel):
    message: str = Field(max_length=500)

    @field_validator("message")
    @classmethod
    def _says_something(cls, v: str) -> str:
        if len(v.strip()) < 3:
            raise FormError("Write a short message for the patient.")
        return v


# --- tests the doctor is waiting for ----------------------------------------------


class ExpectedIn(BaseModel):
    kind: Literal["lab", "radiology"]
    description: str = Field(max_length=200)
    due_on: date

    @field_validator("description")
    @classmethod
    def _names_a_test(cls, v: str) -> str:
        if not v.strip():
            raise FormError("Say which test you are waiting for.")
        return v

    @field_validator("due_on")
    @classmethod
    def _still_to_come(cls, v: date) -> date:
        if v < local_day(datetime.now(timezone.utc)):
            raise FormError("Choose today or a later day.")
        return v


class ExpectedOut(ORM):
    id: str
    patient_id: str
    consultation_id: str | None
    kind: str
    description: str
    due_on: date
    status: str
    result_id: str | None


class MatchOut(ExpectedOut):
    likely: bool


class MatchIn(BaseModel):
    result_id: str


class PracticeMessages(BaseModel):
    follow_up_invites: bool
    missed_visit_messages: bool
    account_reminders: bool
