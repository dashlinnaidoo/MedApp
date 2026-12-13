"""Create a demo practice with made-up data. Never use real patient data in dev.

    python -m app.seed
"""

from datetime import date, datetime, timedelta, timezone

from .db import Base, SessionLocal, engine
from .models import (
    Appointment,
    BookingSource,
    ContactChannel,
    Patient,
    Practice,
    Role,
    StaffUser,
)
from .security import hash_password
from .services import new_reference

DEMO_PASSWORD = "demo-password-123"


def run() -> None:
    Base.metadata.create_all(engine)
    db = SessionLocal()
    if db.query(Practice).first():
        print("Already seeded.")
        return
    practice = Practice(name="Demo Family Practice", bhf_practice_number="0000000")
    db.add(practice)
    db.flush()
    staff = [
        ("reception@demo.test", "Thandi Reception", Role.receptionist),
        ("doctor@demo.test", "Dr Demo Patel", Role.doctor),
        ("nurse@demo.test", "Sister Demo", Role.nurse),
        ("manager@demo.test", "Demo Manager", Role.practice_manager),
    ]
    users = {}
    for email, name, role in staff:
        u = StaffUser(practice_id=practice.id, email=email, full_name=name, role=role,
                      password_hash=hash_password(DEMO_PASSWORD))
        db.add(u)
        users[role] = u
    db.flush()

    smartphone = Patient(practice_id=practice.id, first_name="Sarah", last_name="Example",
                         date_of_birth=date(1990, 4, 12), id_number="9004120000000",
                         mobile_number="+27820000001", contact_channel=ContactChannel.app,
                         medical_aid_scheme="Demo Scheme", medical_aid_number="DEMO123",
                         dependant_code="00")
    no_phone = Patient(practice_id=practice.id, first_name="Joseph", last_name="Sample",
                       date_of_birth=date(1948, 9, 2), id_number="4809020000000",
                       contact_channel=ContactChannel.proxy, proxy_name="Grace Sample",
                       proxy_mobile="+27820000002", proxy_relationship="Daughter",
                       registered_by_staff=True)
    db.add_all([smartphone, no_phone])
    db.flush()

    base = datetime.now(timezone.utc).replace(hour=9, minute=0, second=0, microsecond=0)
    for i, p in enumerate([smartphone, no_phone]):
        db.add(Appointment(practice_id=practice.id, patient_id=p.id,
                           practitioner_id=users[Role.doctor].id,
                           starts_at=base + timedelta(minutes=15 * i),
                           source=BookingSource.reception, reference=new_reference()))
    db.commit()
    print(f"Seeded practice {practice.id}")
    print(f"Staff sign-in: reception@demo.test / {DEMO_PASSWORD}")


if __name__ == "__main__":
    run()
