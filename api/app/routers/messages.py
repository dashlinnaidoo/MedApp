"""Messages reception still has to print, for patients without a phone or whose
messages couldn't be sent to one."""

import re
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import OutboundMessage, Patient, StaffUser
from ..notifications import SIGN_IN_CODE
from ..realtime import hub
from ..schemas import PrintMessageOut
from ..security import FRONT_DESK, require_roles

router = APIRouter(prefix="/messages", tags=["messages"])
DB = Annotated[Session, Depends(get_db)]
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]


def _on_paper(body: str) -> str:
    """Links are no use on paper."""
    return re.sub(r"(Add it to your calendar|Calendar|Get ready before you come): \S+ ?", "", body).strip()


@router.get("/to-print", response_model=list[PrintMessageOut])
def to_print(user: Staff, db: DB):
    """The last 30 days, oldest first."""
    rows = db.execute(
        select(OutboundMessage, Patient)
        .join(Patient, Patient.id == OutboundMessage.patient_id)
        .where(
            OutboundMessage.practice_id == user.practice_id,
            OutboundMessage.status == "print_at_reception",
            OutboundMessage.title.is_not(None),
            OutboundMessage.title != SIGN_IN_CODE,
            OutboundMessage.created_at > datetime.now(timezone.utc) - timedelta(days=30),
        )
        .order_by(OutboundMessage.created_at)
    )
    return [
        PrintMessageOut(
            id=m.id,
            patient_id=p.id,
            patient_name=f"{p.first_name} {p.last_name}",
            title=m.title,
            body=_on_paper(m.body),
            created_at=m.created_at,
        )
        for m, p in rows
    ]


@router.post("/{message_id}/printed", status_code=204)
def printed(message_id: str, user: Staff, db: DB):
    m = db.get(OutboundMessage, message_id)
    if m is None or m.practice_id != user.practice_id:
        raise HTTPException(404, "Message not found")
    first = db.execute(
        update(OutboundMessage)
        .where(OutboundMessage.id == m.id, OutboundMessage.status == "print_at_reception")
        .values(status="printed")
    )
    if first.rowcount == 1:  # a second tap changes nothing
        audit.record(
            db, practice_id=user.practice_id, actor=user.id, action="print", entity="message", entity_id=m.id
        )
        db.commit()
        hub.notify(user.practice_id, {"type": "messages.changed"})
