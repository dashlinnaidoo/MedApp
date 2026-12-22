"""Which coming visits still need something, and what each medical scheme asks for."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import BookingSource, Role, SchemeRule, StaffUser
from ..readiness import coming_visits, readiness, to_do
from ..schemas import AppointmentOut
from ..schemas_before_visit import (
    ReadyItemOut,
    SchemeRuleIn,
    SchemeRuleOut,
    VisitReadinessOut,
)
from ..security import FRONT_DESK, require_roles
from .appointments import _appt

router = APIRouter(tags=["getting ready"])
DB = Annotated[Session, Depends(get_db)]
Staff = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK))]
Office = Annotated[StaffUser, Depends(require_roles(*FRONT_DESK, Role.billing_admin))]
Manager = Annotated[StaffUser, Depends(require_roles(Role.practice_manager))]


def _out(appt, ready: bool, items) -> VisitReadinessOut:
    return VisitReadinessOut(
        appointment=AppointmentOut.model_validate(appt),
        ready=ready,
        items=[ReadyItemOut.model_validate(i) for i in items],
    )


@router.get("/appointments/{appointment_id}/readiness", response_model=VisitReadinessOut)
def one(appointment_id: str, user: Staff, db: DB):
    appt = _appt(db, user.practice_id, appointment_id)
    result = readiness(db, appt)
    return _out(appt, result.ready, result.items)


@router.get("/getting-ready", response_model=list[VisitReadinessOut])
def not_ready(user: Office, db: DB, days: Annotated[int, Query(ge=1, le=14)] = 3):
    """Visits in the coming days that aren't ready, soonest first."""
    out = []
    for appt in coming_visits(db, user.practice_id, datetime.now(timezone.utc), timedelta(days=days)):
        result = readiness(db, appt)
        items = result.items
        if appt.source == BookingSource.walk_in:
            # They are at the desk already. Only their medical aid still has to be checked.
            items = [i for i in to_do(result) if i.key == "membership"]
        if items and not result.ready:
            out.append(_out(appt, False, items))
    return out


# --- what each scheme asks for -----------------------------------------------------


@router.get("/scheme-rules", response_model=list[SchemeRuleOut])
def scheme_rules(user: Office, db: DB):
    return list(
        db.scalars(
            select(SchemeRule).where(SchemeRule.practice_id == user.practice_id).order_by(SchemeRule.scheme)
        )
    )


@router.put("/scheme-rules", response_model=SchemeRuleOut)
def save_scheme_rule(body: SchemeRuleIn, user: Manager, db: DB):
    """One set of rules for each scheme: saving again replaces them."""
    rule = db.scalar(
        select(SchemeRule).where(
            SchemeRule.practice_id == user.practice_id, func.lower(SchemeRule.scheme) == body.scheme.lower()
        )
    )
    if rule is None:
        rule = SchemeRule(practice_id=user.practice_id, scheme=body.scheme)
        db.add(rule)
    for k, v in body.model_dump(exclude={"scheme"}).items():
        setattr(rule, k, v)
    db.flush()
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="update",
        entity="scheme_rule",
        entity_id=rule.id,
    )
    db.commit()
    return rule


@router.delete("/scheme-rules/{rule_id}", status_code=204)
def remove_scheme_rule(rule_id: str, user: Manager, db: DB):
    rule = db.get(SchemeRule, rule_id)
    if rule is None or rule.practice_id != user.practice_id:
        raise HTTPException(404, "These rules were already removed")
    db.delete(rule)
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="delete",
        entity="scheme_rule",
        entity_id=rule_id,
    )
    db.commit()
