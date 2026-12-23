from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import audit
from ..clinical_summary import clinical_summary
from ..db import get_db
from ..models import StaffUser
from ..schemas_visit import ClinicalSummaryOut
from ..security import CLINICAL, require_roles
from .patients import get_patient

router = APIRouter(tags=["consultations"])


@router.get("/patients/{patient_id}/clinical-summary", response_model=ClinicalSummaryOut)
def summary(patient_id: str, user: Annotated[StaffUser, Depends(require_roles(*CLINICAL))],
            db: Annotated[Session, Depends(get_db)]):
    """The patient's story for beside the notes: visits, medicines, results, documents, benefits."""
    patient = get_patient(db, user.practice_id, patient_id)
    out = clinical_summary(db, patient)
    audit.record(db, practice_id=user.practice_id, actor=user.id, action="view",
                 entity="clinical_summary", entity_id=patient.id)
    db.commit()
    return out
