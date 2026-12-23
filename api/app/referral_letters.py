"""The first draft of a referral letter, from what the doctor has filled in. The doctor edits it."""

from sqlalchemy.orm import Session

from .clinical_summary import clinical_summary
from .models import Consultation, Patient

VITALS = (
    ("pulse", "pulse {}"),
    ("temperature_c", "temperature {} °C"),
    ("resp_rate", "breathing rate {}"),
    ("spo2", "SpO2 {}%"),
    ("glucose_mmol", "glucose {} mmol/L"),
    ("weight_kg", "weight {} kg"),
)


def _vitals(v: dict) -> str:
    parts = []
    if v.get("bp_systolic") and v.get("bp_diastolic"):
        parts.append(f"BP {v['bp_systolic']}/{v['bp_diastolic']}")
    parts += [words.format(v[k]) for k, words in VITALS if v.get(k) is not None]
    return ", ".join(parts)


def _medicines(db: Session, c: Consultation, patient: Patient) -> str:
    rows = [r for r in c.prescriptions if (r.get("medicine") or "").strip()]
    named = {r["medicine"].strip().lower() for r in rows}
    for m in clinical_summary(db, patient).medicines:
        if m.state != "past" and m.prescription.medicine.strip().lower() not in named:
            rows.append(m.prescription.model_dump())
    return "; ".join(
        " ".join(x for x in (r["medicine"].strip(), r.get("dose"), (r.get("frequency") or "").lower()) if x)
        for r in rows
    )


def draft_letter(db: Session, c: Consultation, to_name: str, reason: str) -> str:
    """The doctor's private consultation notes are never copied into a letter."""
    p = db.get(Patient, c.patient_id)
    who = f"{p.first_name} {p.last_name}, born {p.date_of_birth:%d %B %Y}"
    if p.id_number:
        who += f" (ID {p.id_number})"
    facts = (
        ("Reason for referral", reason),
        ("History", c.symptoms),
        ("Examination", c.examination),
        ("Vitals", _vitals(c.vitals)),
        ("Diagnosis", "; ".join(f"{d.get('description') or d['code']} ({d['code']})" for d in c.diagnoses)),
        ("Treatment so far", c.treatment_plan),
        ("Medicine", _medicines(db, c, p)),
        ("Chronic conditions", ", ".join(p.chronic_conditions or [])),
        ("Allergies", ", ".join(p.allergies or []) or "none recorded"),
    )
    body = "\n".join(f"{label}: {text.strip()}" for label, text in facts if (text or "").strip())
    return (
        f"Dear {to_name},\n\nThank you for seeing {who}.\n\n{body}\n\n"
        "Please let me know what you find and how I can help with further care.\n\nKind regards"
    )
