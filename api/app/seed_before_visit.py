"""Demo settings for everything before the visit. Called by ``app.seed``; all made up."""

from datetime import date, time, timedelta

from sqlalchemy.orm import Session

from .models import Patient, PracticeForm, SchemeRule, StaffUser, UrgentSlot, VisitType, WaitlistEntry

# Name, minutes, patients can book it, price.
VISIT_TYPES = [
    ("General consultation", 15, True, "0190"),
    ("Follow-up", 15, True, "0190"),
    ("New patient", 30, True, "0191"),
    ("Chronic review", 30, True, "0191"),
    ("Sick child", 15, True, "0190"),
    ("Chronic medication repeat", 15, True, "0190"),
    ("Sick note", 15, True, "0190"),
    ("Results discussion", 15, True, "0190"),
    ("Vaccination", 15, True, "0308"),
    ("Wound care", 30, False, "0436"),
    ("Pap smear", 30, False, "0191"),
    ("Medical / insurance exam", 45, False, "0192"),
    ("Procedure", 45, False, None),
]

HEALTH_QUESTIONS = [
    ("meds", "Which medicine do you take at the moment?", "long_text", False, []),
    ("allergy", "Are you allergic to any medicine?", "yes_no", True, []),
    ("which", "If yes, which medicine?", "text", False, []),
    ("smoke", "Do you smoke?", "choice", True, ["No", "I used to", "Yes"]),
    ("change", "Has anything about your health changed in the past year?", "long_text", False, []),
]


def add(
    db: Session, practice_id: str, doctor: StaffUser, thabo: Patient, pieter: Patient, today: date
) -> None:
    for order, (name, minutes, online, code) in enumerate(VISIT_TYPES, 1):
        db.add(
            VisitType(
                practice_id=practice_id,
                name=name,
                minutes=minutes,
                online=online,
                tariff_code=code,
                order=order,
            )
        )
    db.add(
        PracticeForm(
            practice_id=practice_id,
            title="Health questions",
            intro="Your answers help the doctor prepare. Only the doctor and nurse can read them.",
            questions=[
                {"id": id_, "label": label, "type": type_, "required": required, "options": options}
                for id_, label, type_, required, options in HEALTH_QUESTIONS
            ],
        )
    )
    # Dr Patel keeps two times each weekday for patients who must be seen today.
    for weekday in range(5):
        for start in (time(11, 45), time(15, 30)):
            db.add(
                UrgentSlot(
                    practice_id=practice_id, practitioner_id=doctor.id, weekday=weekday, start_time=start
                )
            )
    for scheme, papers, note in (
        ("Sunrise Health", ["medical_aid_card"], "Phone the scheme before booking any procedure."),
        ("Karoo Medical Scheme", ["medical_aid_card", "Chronic medicine approval"], ""),
    ):
        db.add(
            SchemeRule(
                practice_id=practice_id,
                scheme=scheme,
                required_documents=papers,
                how_to_claim="Send the claim on the scheme's website.",
                authorisation_note=note,
            )
        )
    # Cancel one of Dr Patel's bookings next week and the time is offered to Thabo first.
    for patient, days in ((thabo, 14), (pieter, 10)):
        db.add(
            WaitlistEntry(
                practice_id=practice_id,
                patient_id=patient.id,
                practitioner_id=doctor.id,
                from_day=today,
                to_day=today + timedelta(days=days),
                visit_type="Follow-up",
            )
        )
        db.flush()
