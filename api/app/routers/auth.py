from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import limits
from ..db import get_db
from ..models import StaffUser
from ..schemas import LoginIn, MeOut, TokenOut
from ..security import (
    NO_ONES_PASSWORD,
    create_access_token,
    must_set_up_mfa,
    signed_in,
    verify_mfa,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["staff auth"])


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Annotated[Session, Depends(get_db)]):
    attempt = limits.StaffSignIn(db, body.email, request)
    user = db.scalar(select(StaffUser).where(StaffUser.email == body.email.strip().lower()))
    # An unknown email takes as long to answer as a wrong password.
    right = verify_password(body.password, user.password_hash if user else NO_ONES_PASSWORD)
    if not user or not user.is_active or not right:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    if user.mfa_secret and not (body.mfa_code or "").strip():
        attempt.not_a_guess()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "Please type the 6-digit code from your authenticator app (MFA)")
    if not verify_mfa(user, body.mfa_code):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "That authenticator code (MFA) is wrong or has expired")
    attempt.succeeded()
    return TokenOut(access_token=create_access_token(user))


@router.get("/me", response_model=MeOut)
def me(user: Annotated[StaffUser, Depends(signed_in)]):
    out = MeOut.model_validate(user)
    out.mfa_enabled, out.must_set_up_mfa = bool(user.mfa_secret), must_set_up_mfa(user)
    return out
