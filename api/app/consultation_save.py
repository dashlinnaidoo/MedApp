"""Saving notes safely: nobody overwrites words they haven't seen, and history stays readable.

Every save counts ``Consultation.version`` up by one. A screen says which version it started
from, and an older one is refused. The full text is kept in ``ConsultationVersion`` when
somebody presses Save, and at most every ten minutes while notes save themselves.
"""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .models import AuditLog, Consultation, ConsultationStatus, ConsultationVersion

KEEP_EVERY = timedelta(minutes=10)
STALE = "These notes were changed on another screen. Compare the two before saving yours."
SIGNED = "This visit has already been signed, so these notes no longer save by themselves."


def check_base(c: Consultation, base_version: int | None) -> None:
    if base_version is not None and base_version != c.version:
        raise HTTPException(409, STALE)


def claim_version(db: Session, c: Consultation, **values) -> None:
    """Take the next version, if the notes are still exactly as they were read. Two saves at
    the same moment, or a save during signing, can't both get through. Undoes the transaction
    and answers 409 for the one that comes second."""
    won = db.execute(
        update(Consultation)
        .where(Consultation.id == c.id, Consultation.version == c.version, Consultation.status == c.status)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if won.rowcount != 1:
        db.rollback()
        db.refresh(c)
        raise HTTPException(409, SIGNED if c.status == ConsultationStatus.signed else STALE)
    for k, v in values.items():
        setattr(c, k, v)


def _last(db: Session, c: Consultation) -> ConsultationVersion | None:
    return db.scalar(
        select(ConsultationVersion)
        .where(ConsultationVersion.consultation_id == c.id)
        .order_by(ConsultationVersion.id.desc())
        .limit(1)
    )


def _keep(db: Session, c: Consultation, snapshot: dict, by: str, reason: str | None, at: datetime) -> None:
    db.add(
        ConsultationVersion(
            consultation_id=c.id,
            version=c.version,
            snapshot=snapshot,
            edited_by=by,
            reason=reason,
            edited_at=at,
        )
    )


def keep_unsaved(db: Session, c: Consultation, snapshot: dict, user_id: str | None = None) -> None:
    """Text that only saved itself so far gets its own version before somebody else types over
    it (``user_id`` is that person), or before it is signed (``None``)."""
    last = _last(db, c)
    if last is not None and last.version >= c.version:
        return
    edit = db.scalar(
        select(AuditLog)
        .where(
            AuditLog.practice_id == c.practice_id,
            AuditLog.entity == "consultation",
            AuditLog.entity_id == c.id,
            AuditLog.action.in_(("create", "update", "autosave", "amend")),
        )
        .order_by(AuditLog.id.desc())
        .limit(1)
    )
    if edit is not None and edit.actor != user_id:
        _keep(db, c, snapshot, edit.actor, None, edit.at)


def keep_version(
    db: Session, c: Consultation, snapshot: dict, user_id: str, *, autosave: bool, reason: str | None = None
) -> None:
    now = datetime.now(timezone.utc)
    if autosave:
        db.flush()
        last = _last(db, c)
        if last is not None and last.edited_at > now - KEEP_EVERY:
            return
    _keep(db, c, snapshot, user_id, reason, now)


def refuse_autosave_when_signed(c: Consultation) -> None:
    if c.status == ConsultationStatus.signed:
        raise HTTPException(409, SIGNED)
