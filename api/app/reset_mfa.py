"""Take two-step sign-in off an account, for a practice whose only manager lost
their phone. Check who is asking first. They then sign in and set it up again.

    python -m app.reset_mfa manager@yourpractice.co.za
"""

import sys

from sqlalchemy import select

from .db import SessionLocal
from .models import StaffUser
from .routers.mfa import forget


def main(email: str) -> int:
    with SessionLocal() as db:
        user = db.scalar(select(StaffUser).where(StaffUser.email == email.strip().lower()))
        if user is None:
            print("No staff member has that email.")
            return 1
        forget(db, user, "command_line")
        db.commit()
        print(f"Two-step sign-in is off for {user.email}.")
        return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    sys.exit(main(sys.argv[1]))
