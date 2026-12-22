"""What the automatic reply may tell patients about the practice."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import Practice, Role, StaffUser, Tariff
from ..security import require_roles

router = APIRouter(prefix="/practice/answers", tags=["staff & calendars"])
DB = Annotated[Session, Depends(get_db)]
Manager = Annotated[StaffUser, Depends(require_roles(Role.practice_manager))]
WORDS = ("opening_hours", "directions", "emergency_note")


class AnswersIn(BaseModel):
    opening_hours: str | None = Field(default=None, max_length=1000)
    directions: str | None = Field(default=None, max_length=1000)
    emergency_note: str | None = Field(default=None, max_length=500)
    # The codes of the prices patients may see.
    prices: list[str]


class PriceOut(BaseModel):
    code: str
    description: str
    amount_cents: int
    shown: bool


class AnswersOut(BaseModel):
    opening_hours: str | None
    directions: str | None
    emergency_note: str | None
    prices: list[PriceOut]


def _tariffs(db: Session, practice_id: str) -> list[Tariff]:
    return list(db.scalars(select(Tariff).where(Tariff.practice_id == practice_id).order_by(Tariff.code)))


def _out(db: Session, practice_id: str) -> AnswersOut:
    p = db.get(Practice, practice_id)
    return AnswersOut(
        **{k: getattr(p, k) for k in WORDS},
        prices=[
            PriceOut(
                code=t.code,
                description=t.description,
                amount_cents=t.amount_cents,
                shown=bool(t.show_to_patients),
            )
            for t in _tariffs(db, practice_id)
        ],
    )


@router.get("", response_model=AnswersOut)
def get_answers(user: Manager, db: DB):
    return _out(db, user.practice_id)


@router.put("", response_model=AnswersOut)
def save_answers(body: AnswersIn, user: Manager, db: DB):
    """Anything left empty is answered by a person instead."""
    tariffs = _tariffs(db, user.practice_id)
    if set(body.prices) - {t.code for t in tariffs}:
        raise HTTPException(
            422, "One of those prices isn't on your price list any more. Refresh and try again."
        )
    p = db.get(Practice, user.practice_id)
    for k in WORDS:
        setattr(p, k, (getattr(body, k) or "").strip() or None)
    for t in tariffs:
        t.show_to_patients = t.code in body.prices
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="update",
        entity="practice",
        entity_id=p.id,
        detail={"fields": [*WORDS, "prices"]},
    )
    db.commit()
    return _out(db, user.practice_id)
