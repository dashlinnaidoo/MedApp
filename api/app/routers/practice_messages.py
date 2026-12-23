"""Which messages the practice sends by itself. The manager decides."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import Practice, Role, StaffUser
from ..schemas_checkout import PracticeMessages
from ..security import require_roles

router = APIRouter(prefix="/practice/messages", tags=["staff & calendars"])
DB = Annotated[Session, Depends(get_db)]
Manager = Annotated[StaffUser, Depends(require_roles(Role.practice_manager))]
SWITCHES = tuple(PracticeMessages.model_fields)


def _out(p: Practice) -> PracticeMessages:
    return PracticeMessages(**{k: getattr(p, f"send_{k}") is not False for k in SWITCHES})


@router.get("", response_model=PracticeMessages)
def read(user: Manager, db: DB):
    return _out(db.get(Practice, user.practice_id))


@router.put("", response_model=PracticeMessages)
def save(body: PracticeMessages, user: Manager, db: DB):
    p = db.get(Practice, user.practice_id)
    for k in SWITCHES:
        setattr(p, f"send_{k}", getattr(body, k))
    audit.record(
        db,
        practice_id=p.id,
        actor=user.id,
        action="update",
        entity="practice_messages",
        entity_id=p.id,
        detail=body.model_dump(),
    )
    db.commit()
    return _out(p)
