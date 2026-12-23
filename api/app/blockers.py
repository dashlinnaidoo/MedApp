"""What is holding a patient up right now: worked out from the live data, never stored.

Only for people who are here today. It says what still has to happen and never why the
patient came, because reception reads it.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .billing import awaiting_medical_aid, paid_cents, total_cents
from .models import Appointment, AppointmentStatus, Consultation, Invoice, InvoiceStatus
from .readiness import readiness, to_do
from .schemas_visit import StaffAppointmentOut
from .services import WAITING, day_bounds
from .tasks import staff_in_role

S = AppointmentStatus


@dataclass(frozen=True)
class Blocker:
    key: str
    label: str
    # The staff website page where it is put right.
    fix_link: str


def _before_the_doctor(db: Session, appt: Appointment) -> list[Blocker]:
    out = []
    unfinished = {i.key: i for i in to_do(readiness(db, appt))}
    if "membership" in unfinished:
        out.append(Blocker("medical_aid", "Medical aid not verified", unfinished["membership"].fix_link))
    if "forms" in unfinished:
        out.append(Blocker("forms", "Forms not filled in", unfinished["forms"].fix_link))
    if appt.status != S.ready_for_doctor and staff_in_role(db, appt.practice_id, "nurse"):
        vitals = db.scalar(select(Consultation.vitals).where(Consultation.appointment_id == appt.id))
        if not vitals:
            out.append(Blocker("vitals", "Vitals not done", f"/consult/{appt.id}"))
            return out  # the nurse comes first, so a busy doctor isn't what they wait for
    busy = appt.practitioner_id and db.scalar(
        select(Appointment.id)
        .where(Appointment.practitioner_id == appt.practitioner_id, Appointment.status == S.with_doctor)
        .limit(1)
    )
    if busy:
        out.append(Blocker("doctor_busy", "Doctor busy with another patient", "/reception"))
    return out


def _after_the_doctor(db: Session, appt: Appointment) -> list[Blocker]:
    start, end = day_bounds(datetime.now(timezone.utc))
    if not start <= appt.starts_at <= end:
        return []  # they went home; an unpaid account is on the billing page
    inv = db.scalar(
        select(Invoice)
        .join(Consultation, Consultation.id == Invoice.consultation_id)
        .where(Consultation.appointment_id == appt.id)
    )
    if inv is None or inv.status == InvoiceStatus.void:
        return []
    if inv.status == InvoiceStatus.draft:
        return [Blocker("bill", "Waiting for the bill", "/reception")]
    # What the medical aid still has to pay is not the patient's to settle now.
    if total_cents(inv) - paid_cents(inv) - awaiting_medical_aid(inv) > 0:
        return [Blocker("payment", "Payment due", "/billing")]
    return []


def blockers(db: Session, appt: Appointment) -> list[Blocker]:
    if appt.status in WAITING:
        return _before_the_doctor(db, appt)
    if appt.status == S.completed:
        return _after_the_doctor(db, appt)
    return []


def with_holding_up(db: Session, appt: Appointment) -> StaffAppointmentOut:
    out = StaffAppointmentOut.model_validate(appt)
    labels = [b.label for b in blockers(db, appt)]
    if labels:
        out.holding_up = ", ".join([labels[0], *(x[0].lower() + x[1:] for x in labels[1:])])
    return out
