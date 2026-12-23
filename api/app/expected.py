"""Tests a doctor asked for, so that a result that never arrives is noticed.

A result is never matched by itself: the doctor may wait for one test and get
another. When staff capture a result they are shown what is still being waited
for, and say which one it is.
"""

import re
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import audit
from .models import ExpectedResult, PatientResult, StaffUser
from .tasks import close_tasks


def key(e: ExpectedResult) -> str:
    return f"expected_result:{e.id}"


def _record(db: Session, e: ExpectedResult, actor: str, action: str) -> None:
    audit.record(
        db,
        practice_id=e.practice_id,
        actor=actor,
        action=action,
        entity="expected_result",
        entity_id=e.id,
        detail={"patient_id": e.patient_id},
    )


def waiting(db: Session, patient_id: str, kind: str | None = None) -> list[ExpectedResult]:
    stmt = select(ExpectedResult).where(
        ExpectedResult.patient_id == patient_id, ExpectedResult.status == "waiting"
    )
    if kind:
        stmt = stmt.where(ExpectedResult.kind == kind)
    return list(db.scalars(stmt.order_by(ExpectedResult.due_on, ExpectedResult.created_at)))


def add(
    db: Session, user: StaffUser, patient_id: str, visit_id: str, kind: str, description: str, due_on: date
) -> ExpectedResult:
    """A second tap gives the same one. The caller holds the patient's lock and commits."""
    text = " ".join(description.split())
    for e in waiting(db, patient_id, kind):
        if e.consultation_id == visit_id and e.description.casefold() == text.casefold():
            return e
    e = ExpectedResult(
        practice_id=user.practice_id,
        patient_id=patient_id,
        consultation_id=visit_id,
        kind=kind,
        description=text,
        due_on=due_on,
        created_by=user.id,
    )
    db.add(e)
    db.flush()
    _record(db, e, user.id, "create")
    return e


def _words(*texts: str | None) -> set[str]:
    found = set(re.findall(r"[a-z0-9]{3,}", " ".join(t or "" for t in texts).casefold()))
    return found - {"the", "and", "for", "test", "tests", "blood", "scan", "ray", "with"}


def likely(e: ExpectedResult, r: PatientResult) -> bool:
    """The two share a word that says which test it is. Only used to put it first."""
    names = [str(v.get("name", "")) + " " + str(v.get("code") or "") for v in r.values or []]
    return bool(_words(e.description) & _words(r.panel, r.modality, r.body_region, *names))


def possible(db: Session, r: PatientResult) -> list[tuple[ExpectedResult, bool]]:
    if _matched(db, r) is not None:
        return []
    rows = [(e, likely(e, r)) for e in waiting(db, r.patient_id, r.kind.value)]
    return sorted(rows, key=lambda row: not row[1])


def _matched(db: Session, r: PatientResult) -> ExpectedResult | None:
    return db.scalar(
        select(ExpectedResult).where(ExpectedResult.result_id == r.id, ExpectedResult.status == "received")
    )


def _move(db: Session, e: ExpectedResult, before: str, **values) -> bool:
    done = db.execute(
        update(ExpectedResult)
        .where(ExpectedResult.id == e.id, ExpectedResult.status == before)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    db.refresh(e)
    return done.rowcount == 1


def match(db: Session, user: StaffUser, e: ExpectedResult, r: PatientResult) -> ExpectedResult:
    """The caller commits."""
    if e.patient_id != r.patient_id:
        raise HTTPException(404, "Result not found")
    if e.kind != r.kind.value:
        raise HTTPException(409, "This is a different kind of result.")
    if e.status == "received" and e.result_id == r.id:
        return e
    if not _move(db, e, "waiting", status="received", result_id=r.id):
        if e.status == "received" and e.result_id == r.id:
            return e
        raise HTTPException(409, "Nobody is waiting for this test any more.")
    close_tasks(db, e.practice_id, key(e), outcome="The result is captured", actor=user.id)
    _record(db, e, user.id, "match")
    return e


def cancel(db: Session, user: StaffUser, e: ExpectedResult) -> ExpectedResult:
    """The test is no longer needed. The caller commits."""
    if _move(db, e, "waiting", status="cancelled"):
        close_tasks(db, e.practice_id, key(e), outcome="No longer needed", actor=user.id)
        _record(db, e, user.id, "cancel")
    elif e.status == "received":
        raise HTTPException(409, "The result has already arrived.")
    return e


def result_removed(db: Session, user: StaffUser, r: PatientResult) -> None:
    """It was captured in error, so the real one is still on its way. The caller commits."""
    e = _matched(db, r)
    if e is not None and _move(db, e, "received", status="waiting", result_id=None):
        _record(db, e, user.id, "reopen")
