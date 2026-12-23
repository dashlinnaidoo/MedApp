"""What a doctor wants to know at a glance, for beside the notes."""

import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import documents as docs
from .billing import add_months
from .claim_schemas import BenefitCheckOut
from .claims import latest_benefit_check
from .models import Consultation, ConsultationStatus, Patient, PatientResult
from .scheduling import local_day
from .schemas_visit import ClinicalSummaryOut, MedicineOut, PastVisitOut, SummaryResultOut

LENGTH = re.compile(r"(\d{1,3}) (day|week|month|year)s?( \(chronic\))?", re.IGNORECASE)
LONG_AGO = timedelta(days=183)


def add_length(start: date, count: int, unit: str) -> date:
    if unit in ("month", "year"):
        return add_months(start, count * (12 if unit == "year" else 1))
    return start + timedelta(days=count * (7 if unit == "week" else 1))


def lasts_until(rx: dict, prescribed: date) -> date | None:
    """The last day this medicine was meant for, with its repeats. None when the script doesn't say."""
    if "stat" in (rx.get("frequency") or "").lower():
        return prescribed
    # Before there was a box for the duration, it was typed under the instructions.
    text = (rx.get("duration") or rx.get("instructions") or "").strip()
    m = LENGTH.fullmatch(text)
    if m is None:
        return None
    return add_length(prescribed, int(m[1]) * (1 + int(rx.get("repeats") or 0)), m[2].lower())


def _medicines(signed: list[Consultation], today: date) -> list[MedicineOut]:
    """Each medicine once, from its newest script. ``signed`` is newest first."""
    seen, out = set(), []
    for c in signed:
        prescribed = local_day(c.signed_at or c.created_at)
        for rx in c.prescriptions:
            name = " ".join((rx.get("medicine") or "").lower().split())
            if not name or name in seen:
                continue
            seen.add(name)
            until = lasts_until(rx, prescribed)
            if until is None:
                state = "unknown" if today - prescribed < LONG_AGO else "past"
            else:
                state = "current" if until >= today else "past"
            out.append(MedicineOut(prescription=rx, prescribed_on=prescribed, until=until, state=state,
                                   doctor_name=c.practitioner_name))
    order = ("current", "unknown", "past")
    return sorted(out, key=lambda m: order.index(m.state))


def clinical_summary(db: Session, patient: Patient) -> ClinicalSummaryOut:
    signed = list(db.scalars(select(Consultation).where(
        Consultation.practice_id == patient.practice_id, Consultation.patient_id == patient.id,
        Consultation.status == ConsultationStatus.signed,
    ).order_by(Consultation.created_at.desc())))
    results = db.scalars(select(PatientResult).where(
        PatientResult.practice_id == patient.practice_id, PatientResult.patient_id == patient.id,
        PatientResult.removed_at.is_(None),
    ).order_by(PatientResult.taken_on.desc(), PatientResult.created_at.desc()).limit(5))
    check = latest_benefit_check(db, patient.id)
    return ClinicalSummaryOut(
        allergies=patient.allergies or [], chronic_conditions=patient.chronic_conditions or [],
        visits=[PastVisitOut(consultation_id=c.id, seen_on=c.created_at, doctor_name=c.practitioner_name,
                             reason=c.symptoms or "", diagnoses=c.diagnoses) for c in signed[:5]],
        medicines=_medicines(signed, local_day(datetime.now(timezone.utc))),
        results=[SummaryResultOut.model_validate(r) for r in results],
        documents=[docs.to_out(d) for d in docs.active_for(db, [patient.id])[:6]],
        benefits=BenefitCheckOut.model_validate(check) if check else None,
    )
