"""Create a demo practice with made-up data. Never use real patient data in dev.

    python -m app.seed
"""

from datetime import date, datetime, time, timedelta, timezone

from .db import Base, SessionLocal, engine
from .models import (
    Appointment,
    BookingSource,
    ContactChannel,
    Patient,
    Practice,
    PractitionerSchedule,
    Role,
    StaffUser,
    Tariff,
)
from .security import hash_password
from .services import new_reference

DEMO_PASSWORD = "demo-password-123"
# Fixed id so the web and mobile .env.example files work without editing.
DEMO_PRACTICE_ID = "00000000-0000-4000-8000-000000000001"


def run() -> None:
    if engine.url.get_backend_name() == "sqlite":
        Base.metadata.create_all(engine)
    db = SessionLocal()
    if db.query(Practice).first():
        print("Already seeded.")
        return
    practice = Practice(id=DEMO_PRACTICE_ID, name="Demo Family Practice", bhf_practice_number="0000000")
    db.add(practice)
    db.flush()
    staff = [
        ("reception@demo.test", "Thandi Reception", Role.receptionist),
        ("doctor@demo.test", "Dr Demo Patel", Role.doctor),
        ("nurse@demo.test", "Sister Demo", Role.nurse),
        ("manager@demo.test", "Demo Manager", Role.practice_manager),
        ("billing@demo.test", "Demo Billing", Role.billing_admin),
    ]
    users = {}
    for email, name, role in staff:
        u = StaffUser(practice_id=practice.id, email=email, full_name=name, role=role,
                      password_hash=hash_password(DEMO_PASSWORD))
        db.add(u)
        users[role] = u
    db.flush()

    # Doctor works Monday to Friday, 08:00 to 17:00, 15-minute slots.
    for wd in range(5):
        db.add(PractitionerSchedule(practice_id=practice.id, practitioner_id=users[Role.doctor].id,
                                    weekday=wd, start_time=time(8, 0), end_time=time(17, 0),
                                    slot_minutes=15))
    # Demo prices only. Load your real practice tariffs before going live.
    for code, desc, rands in [("0190", "GP consultation, level 1", 450),
                              ("0191", "GP consultation, level 2", 620),
                              ("0192", "GP consultation, level 3", 850),
                              ("0308", "Injection", 120)]:
        db.add(Tariff(practice_id=practice.id, code=code, description=desc, amount_cents=rands * 100))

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

    # Two appointments later today (07:00 and 07:15 UTC = 09:00 and 09:15 in SA).
    base = datetime.now(timezone.utc).replace(hour=7, minute=0, second=0, microsecond=0)
    for i, p in enumerate([smartphone, no_phone]):
        db.add(Appointment(practice_id=practice.id, patient_id=p.id,
                           practitioner_id=users[Role.doctor].id,
                           starts_at=base + timedelta(minutes=15 * i),
                           source=BookingSource.reception, reference=new_reference()))
    db.commit()
    print(f"Seeded practice {practice.id}")
    print("Staff sign-ins (password for all: " + DEMO_PASSWORD + "):")
    for email, _name, role in staff:
        print(f"  {role.value:<17} {email}")
    print("Demo patient with the app: mobile 082 000 0001 (the sign-in code prints in the API log)")


if __name__ == "__main__":
    run()
