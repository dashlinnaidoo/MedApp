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
    return bool(code) and pyotp.TOTP(user.mfa_secret).verify(code.strip(), valid_window=1)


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
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> StaffUser:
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
