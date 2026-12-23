"""The practice's kinds of visit. A booking keeps the name as text, so renaming
or removing a kind never changes visits that are already booked."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Tariff, VisitType


def active_types(db: Session, practice_id: str, *, online_only: bool = False) -> list[VisitType]:
    stmt = select(VisitType).where(VisitType.practice_id == practice_id, VisitType.active.is_(True))
    if online_only:
        stmt = stmt.where(VisitType.online.is_(True))
    return list(db.scalars(stmt.order_by(VisitType.order, VisitType.name)))


def find(db: Session, practice_id: str, name: str | None) -> VisitType | None:
    """None when the text isn't one of the practice's kinds of visit."""
    if not name:
        return None
    return db.scalar(
        select(VisitType).where(
            VisitType.practice_id == practice_id, VisitType.name == name.strip(), VisitType.active.is_(True)
        )
    )


def minutes_for(db: Session, practice_id: str, name: str | None) -> int | None:
    """None means the length in the doctor's own calendar."""
    kind = find(db, practice_id, name)
    return kind.minutes if kind else None


def tariff_for(db: Session, practice_id: str, name: str | None) -> Tariff | None:
    """What this kind of visit costs, when the manager linked a price to it."""
    kind = find(db, practice_id, name)
    if kind is None or not kind.tariff_code:
        return None
    return db.scalar(select(Tariff).where(Tariff.practice_id == practice_id, Tariff.code == kind.tariff_code))
