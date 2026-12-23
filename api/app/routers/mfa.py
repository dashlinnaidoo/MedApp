"""Two-step sign-in with an authenticator app.

1. ``setup`` makes a key, which the person adds to their authenticator app.
2. ``confirm`` turns it on with a first right code, so nobody locks themselves
   out with a key that never reached their phone.

These also work with the limited sign-in that staff get when two-step sign-in is
required and they don't have it yet (see ``security.signed_in``).
"""

from typing import Annotated

import pyotp
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlalchemy.orm import Session

from .. import audit, limits
from ..db import get_db
from ..models import Role, StaffUser
from ..schemas import MfaCodeIn, MfaSetupIn, MfaSetupOut, StaffListOut, TokenOut
from ..security import create_access_token, right_code, signed_in, verify_mfa
from .staff import Manager, _get, _out

router = APIRouter(tags=["staff auth"])
DB = Annotated[Session, Depends(get_db)]
Me = Annotated[StaffUser, Depends(signed_in)]
WRONG_CODE = "That code isn't right. Wait for a new code in your authenticator app and type that one."


def _try(db: Session, user: StaffUser) -> str:
    key = limits.key("mfa", user.id)
    limits.check(db, limits.Limit(key, 5, limits.QUARTER))
    return key


@router.post("/auth/mfa/setup", response_model=MfaSetupOut)
def setup(user: Me, db: DB, body: MfaSetupIn | None = None):
    """A key for the authenticator app. To move to another phone, give a code
    from the old one first; until the new one is confirmed, the old one works."""
    if user.mfa_secret:
        code = body.code if body else None
        if not code:
            raise HTTPException(422, "Please type a code from the authenticator app you use now")
        key = _try(db, user)
        if not verify_mfa(user, code):
            raise HTTPException(422, WRONG_CODE)
        limits.clear(db, key)
    # Pressed twice, both answers show the same key.
    db.execute(update(StaffUser).where(StaffUser.id == user.id, StaffUser.mfa_pending_secret.is_(None))
               .values(mfa_pending_secret=pyotp.random_base32()).execution_options(synchronize_session=False))
    db.commit()
    db.refresh(user)
    secret = user.mfa_pending_secret
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="MediFlow Practice")
    return MfaSetupOut(secret=secret, otpauth_uri=uri)


@router.post("/auth/mfa/confirm", response_model=TokenOut)
def confirm(body: MfaCodeIn, user: Me, db: DB):
    pending = user.mfa_pending_secret
    if not pending and not user.mfa_secret:
        raise HTTPException(409, "Please start setting up two-step sign-in first")
    key = _try(db, user)
    if not right_code(pending or user.mfa_secret, body.code):
        raise HTTPException(422, WRONG_CODE)
    if pending:
        turned_on = db.execute(
            update(StaffUser).where(StaffUser.id == user.id, StaffUser.mfa_pending_secret == pending)
            .values(mfa_secret=pending, mfa_pending_secret=None).execution_options(synchronize_session=False))
        if turned_on.rowcount == 1:
            audit.record(db, practice_id=user.practice_id, actor=user.id, action="mfa_on",
                         entity="staff", entity_id=user.id)
        db.commit()
        db.refresh(user)
    limits.clear(db, key)
    return TokenOut(access_token=create_access_token(user))


def forget(db: Session, user: StaffUser, actor: str) -> None:
    """Take two-step sign-in off an account. The caller commits."""
    user.mfa_secret = user.mfa_pending_secret = None
    audit.record(db, practice_id=user.practice_id, actor=actor, action="mfa_reset",
                 entity="staff", entity_id=user.id)


@router.post("/staff/{staff_id}/mfa/reset", response_model=StaffListOut)
def reset(staff_id: str, user: Manager, db: DB):
    """For a colleague who lost their phone. They sign in with their password and set it up again."""
    colleague = _get(db, user.practice_id, staff_id)
    if colleague.id == user.id:
        raise HTTPException(409, "You can't reset your own. Please ask another manager.")
    if colleague.role == Role.system_admin and user.role != Role.system_admin:
        raise HTTPException(403, "Only a system administrator can reset an administrator")
    forget(db, colleague, user.id)
    db.commit()
    return _out(colleague)
