"""Demo data for after the visit. Called by ``app.seed``; all made up."""

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import repeats
from .models import Consultation, ConsultationStatus, ExpectedResult, Patient, Referral, StaffUser
from .referral_letters import draft_letter


def add(db: Session, doctor: StaffUser, joseph: Patient, maria: Patient, thabo: Patient, today: date) -> None:
    def last_visit(p: Patient) -> Consultation:
        return db.scalar(
            select(Consultation)
            .where(Consultation.patient_id == p.id, Consultation.status == ConsultationStatus.signed)
            .order_by(Consultation.signed_at)
            .limit(1)
        )

    # Joseph has been on the same medicine for months, and asks for more of it.
    chronic = last_visit(joseph)
    chronic.prescriptions = [{**rx, "repeats": 5, "quantity": "30"} for rx in chronic.prescriptions]
    chronic.follow_up_due = today - timedelta(days=2)
    last_visit(thabo).follow_up_due = today + timedelta(days=2)
    db.flush()
    repeats.ask(db, joseph, {joseph.id}, chronic.id, "Metformin 500mg", "I have four days of tablets left.")

    for p, what, due in ((joseph, "HbA1c", 4), (thabo, "Throat swab", -1)):
        db.add(
            ExpectedResult(
                practice_id=p.practice_id,
                patient_id=p.id,
                consultation_id=last_visit(p).id,
                kind="lab",
                description=what,
                due_on=today + timedelta(days=due),
                created_by=doctor.id,
            )
        )
    # Nobody has heard yet if Maria went. The job opens a task for reception.
    reason = "Night symptoms despite a daily inhaler. Please assess lung function."
    issued = datetime.combine(today - timedelta(days=30), time(9), tzinfo=timezone.utc)
    db.add(
        Referral(
            practice_id=maria.practice_id,
            patient_id=maria.id,
            consultation_id=last_visit(maria).id,
            practitioner_id=doctor.id,
            to_name="Dr A. Moosa",
            to_speciality="Pulmonologist",
            reason=reason,
            letter=draft_letter(db, last_visit(maria), "Dr A. Moosa", reason),
            status="issued",
            issued_at=issued,
            follow_up_on=today - timedelta(days=2),
            created_at=issued,
        )
    )
    db.commit()
