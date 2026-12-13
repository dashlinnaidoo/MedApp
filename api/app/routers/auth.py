from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import StaffUser
from ..schemas import LoginIn, StaffOut, TokenOut
from ..security import create_access_token, current_user, verify_mfa, verify_password

router = APIRouter(prefix="/auth", tags=["staff auth"])


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Annotated[Session, Depends(get_db)]):
    user = db.scalar(select(StaffUser).where(StaffUser.email == body.email.lower()))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    if not verify_mfa(user, body.mfa_code):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "MFA code required or invalid")
    return TokenOut(access_token=create_access_token(user))


@router.get("/me", response_model=StaffOut)
def me(user: Annotated[StaffUser, Depends(current_user)]):
    return user
