"""After the visit, for patients: one page about it, and its documents to print."""

from fastapi import APIRouter, HTTPException
from sqlalchemy.orm import Session

from .. import audit, checkout, followup
from ..models import Appointment, Patient
from ..schemas_checkout import BookAgainOut, CheckoutOut
from .portal import DB, Me, _allowed_patient_ids

router = APIRouter(prefix="/portal", tags=["checkout"])


def seen(db: Session, patient: Patient, entity: str, entity_id: str, **detail) -> None:
    audit.record(
        db,
        practice_id=patient.practice_id,
        actor=f"patient:{patient.id}",
        action="view",
        entity=entity,
        entity_id=entity_id,
        detail=detail,
    )


@router.get("/visits/{visit_id}/checkout", response_model=CheckoutOut)
def visit_checkout(visit_id: str, patient: Me, db: DB):
    c = checkout.visit_of(db, _allowed_patient_ids(db, patient), visit_id)
    out = checkout.checkout(db, patient, c)
    seen(db, patient, "visit_checkout", c.id)
    db.commit()
    return out


@router.get("/book-again", response_model=BookAgainOut)
def book_again(patient: Me, db: DB, visit: str | None = None, appointment: str | None = None):
    """What to fill in on the booking form: the follow-up of a visit, or a visit they missed."""
    family = _allowed_patient_ids(db, patient)
    if visit:
        return followup.follow_up_booking(db, checkout.visit_of(db, family, visit))
    missed = db.get(Appointment, appointment) if appointment else None
    if missed is None or missed.patient_id not in family:
        raise HTTPException(404, "Appointment not found")
    return followup.book_again(
        db, missed.practice_id, missed.patient_id, missed.practitioner_id, missed.consultation_type, None
    )
