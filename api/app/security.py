"""Staff authentication, MFA and role-based access control."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

import bcrypt
import jwt
import pyotp
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import Role, StaffUser

_bearer = HTTPBearer(auto_error=False)
# What a sign-in is good for when two-step sign-in is required and not set up yet.
MFA_SETUP = "mfa_setup"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:  # longer than bcrypt takes, so it can't be anyone's password
        return False


# Compared with when nobody has that email, so the answer takes as long.
NO_ONES_PASSWORD = "$2b$12$C6UzMDM.H6dfI/f/IKcEeO7ZBwbDPVkxPKkSDD3ZbUFV1rCqH1yMG"


def verify_mfa(user: StaffUser, code: str | None) -> bool:
    if not user.mfa_secret:
        return True
    return right_code(user.mfa_secret, code)


def right_code(secret: str, code: str | None) -> bool:
    code = "".join((code or "").split())  # apps show it as "123 456"
    return bool(code) and pyotp.TOTP(secret).verify(code, valid_window=1)


def must_set_up_mfa(user: StaffUser) -> bool:
    return get_settings().require_staff_mfa and not user.mfa_secret


def create_access_token(user: StaffUser) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.id,
        "practice_id": user.practice_id,
        "role": user.role.value,
        "iat": now,
        "exp": now + timedelta(minutes=s.access_token_minutes),
    }
    if must_set_up_mfa(user):
        payload["scope"] = MFA_SETUP
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def _staff(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> tuple[StaffUser, bool]:
    """Who is signed in, and whether only for setting up two-step sign-in."""
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    if creds is None:
        raise unauthorized
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise unauthorized
    user = db.get(StaffUser, payload.get("sub"))
    if user is None or not user.is_active:
        raise unauthorized
    scope = payload.get("scope")
    if scope not in (None, MFA_SETUP):
        raise unauthorized
    return user, scope == MFA_SETUP or must_set_up_mfa(user)


def signed_in(who: Annotated[tuple[StaffUser, bool], Depends(_staff)]) -> StaffUser:
    """Only for seeing who you are and setting up two-step sign-in."""
    return who[0]


def current_user(who: Annotated[tuple[StaffUser, bool], Depends(_staff)]) -> StaffUser:
    user, only_mfa_setup = who
    if only_mfa_setup:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Please set up two-step sign-in first")
    return user


def require_roles(*roles: Role):
    """Dependency that only lets the listed roles through.

    Each role sees only what its job needs (spec section 3).
    """

    def checker(user: Annotated[StaffUser, Depends(current_user)]) -> StaffUser:
        if user.role not in roles and user.role != Role.system_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role cannot do this")
        return user

    return checker


FRONT_DESK = (Role.receptionist, Role.nurse, Role.doctor, Role.practice_manager)
CLINICAL = (Role.doctor, Role.nurse)
