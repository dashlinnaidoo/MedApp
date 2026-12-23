"""Referral letters: written by a doctor from the visit, printed, and issued."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import Referral, Role, StaffUser
from ..referral_letters import draft_letter
from ..scheduling import local_day
from ..schemas_visit import ReferralIn, ReferralIssueIn, ReferralOut, ReferralUpdate
from ..security import CLINICAL, require_roles
from .consultations import _get as get_consultation

router = APIRouter(tags=["referrals"])
DB = Annotated[Session, Depends(get_db)]
Clinician = Annotated[StaffUser, Depends(require_roles(*CLINICAL))]
Doctor = Annotated[StaffUser, Depends(require_roles(Role.doctor))]
CHASE_AFTER = timedelta(weeks=4)
ISSUED = "This letter has been issued, so it can't be changed. Write a new one instead."


def _get(db: Session, user: StaffUser, referral_id: str) -> Referral:
    r = db.get(Referral, referral_id)
    if r is None or r.practice_id != user.practice_id:
        raise HTTPException(404, "Referral not found")
    return r


def _out(db: Session, r: Referral) -> ReferralOut:
    out = ReferralOut.model_validate(r)
    doctor = db.get(StaffUser, r.practitioner_id)
    out.practitioner_name = doctor.full_name
    out.practitioner_hpcsa_number, out.practitioner_qualification = doctor.hpcsa_number, doctor.qualification
    return out


def _record(db: Session, user: StaffUser, r: Referral, action: str) -> None:
    audit.record(db, practice_id=user.practice_id, actor=user.id, action=action, entity="referral",
                 entity_id=r.id)


@router.post("/consultations/{cid}/referrals", response_model=ReferralOut, status_code=201)
def write(cid: str, body: ReferralIn, user: Doctor, db: DB):
    """A new letter, filled in from the visit so far. It stays a draft until it is issued."""
    c = get_consultation(db, user.practice_id, cid)
    new_id = str(body.request_id) if body.request_id else None
    if new_id and (mine := _same_request(db, user, cid, new_id)):
        return _out(db, mine)
    r = Referral(practice_id=user.practice_id, patient_id=c.patient_id, consultation_id=c.id,
                 practitioner_id=user.id, to_name=body.to_name.strip(),
                 to_speciality=body.to_speciality.strip(),
                 reason=body.reason.strip(), letter=draft_letter(db, c, body.to_name.strip(), body.reason),
                 **({"id": new_id} if new_id else {}))
    db.add(r)
    try:
        db.flush()
    except IntegrityError:  # the other tap got here first
        db.rollback()
        return _out(db, _same_request(db, user, cid, new_id) or _get(db, user, ""))
    _record(db, user, r, "create")
    db.commit()
    return _out(db, r)


def _same_request(db: Session, user: StaffUser, cid: str, referral_id: str) -> Referral | None:
    r = db.get(Referral, referral_id)
    return r if r is not None and (r.practice_id, r.consultation_id) == (user.practice_id, cid) else None


@router.get("/consultations/{cid}/referrals", response_model=list[ReferralOut])
def for_visit(cid: str, user: Clinician, db: DB):
    get_consultation(db, user.practice_id, cid)
    rows = db.scalars(select(Referral).where(
        Referral.practice_id == user.practice_id, Referral.consultation_id == cid,
    ).order_by(Referral.created_at))
    return [_out(db, r) for r in rows]


@router.get("/referrals/{referral_id}", response_model=ReferralOut)
def one(referral_id: str, user: Clinician, db: DB):
    r = _get(db, user, referral_id)
    _record(db, user, r, "view")
    db.commit()
    return _out(db, r)


@router.patch("/referrals/{referral_id}", response_model=ReferralOut)
def edit(referral_id: str, body: ReferralUpdate, user: Doctor, db: DB):
    r = _get(db, user, referral_id)
    changes = {k: v.strip() for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if changes:
        # Never under a letter that is being issued at the same moment.
        done = db.execute(update(Referral).where(Referral.id == r.id, Referral.status == "draft")
                          .values(**changes).execution_options(synchronize_session=False))
        if done.rowcount != 1:
            db.rollback()
            raise HTTPException(409, ISSUED)
        db.refresh(r)
        _record(db, user, r, "update")
        db.commit()
    return _out(db, r)


@router.post("/referrals/{referral_id}/issue", response_model=ReferralOut)
def issue(referral_id: str, user: Doctor, db: DB, body: ReferralIssueIn | None = None):
    """The letter goes to the patient. From ``follow_up_on`` the practice asks if they were seen."""
    r = _get(db, user, referral_id)
    now = datetime.now(timezone.utc)
    chase = (body.follow_up_on if body else None) or local_day(now) + CHASE_AFTER
    if r.status == "draft":
        if not r.letter.strip():
            raise HTTPException(422, "The letter is empty. Write it first.")
        if chase < local_day(now):
            raise HTTPException(422, "Choose a follow-up date from today onwards.")
    first = db.execute(update(Referral).where(Referral.id == r.id, Referral.status == "draft")
                       .values(status="issued", issued_at=now, follow_up_on=chase)
                       .execution_options(synchronize_session=False))
    db.refresh(r)
    if first.rowcount == 1:
        _record(db, user, r, "issue")
    db.commit()
    return _out(db, r)


@router.delete("/referrals/{referral_id}", status_code=204)
def throw_away(referral_id: str, user: Doctor, db: DB):
    r = _get(db, user, referral_id)
    if r.status != "draft":
        raise HTTPException(409, ISSUED)
    _record(db, user, r, "delete")
    db.delete(r)
    db.commit()
