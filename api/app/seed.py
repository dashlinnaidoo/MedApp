"""Create a demo practice with made-up people and a realistic day.

    python -m app.seed            # only if the database is empty
    python -m app.seed --reset    # wipe everything and start again

Never use real patient data in development. All names, ID numbers, phone
numbers and medical aid details below are invented.
"""

import sys
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from . import audit, readiness, results_catalogue, seed_before_visit, seed_checkout, seed_visit_flow
from .billing import draft_from_consultation
from .config import get_settings
from .db import Base, SessionLocal, engine, prepare_sqlite
from .models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Consultation,
    ConsultationStatus,
    ConsultationVersion,
    ContactChannel,
    DayOff,
    InvoiceStatus,
    OutboundMessage,
    Patient,
    PatientResult,
    Payment,
    PaymentMethod,
    Practice,
    PractitionerSchedule,
    ResultKind,
    Role,
    StaffUser,
    Tariff,
)
from .routers.consultations import build_patient_summary
from .security import hash_password
from .seed_claims import demo_claims
from .seed_messages import add_conversations
from .services import new_reference
from .tasks import open_task, sweep_tasks

# Short on purpose, for demos only. Real staff accounts need 10+ characters.
DEMO_PASSWORD = "1234"
# Fixed id so the web and mobile .env.example files work without editing.
DEMO_PRACTICE_ID = "00000000-0000-4000-8000-000000000001"

STAFF = [
    ("reception@demo.test", "Thandi Mokoena", Role.receptionist),
    ("doctor@demo.test", "Dr Priya Patel", Role.doctor),
    ("doctor2@demo.test", "Dr Sipho Dlamini", Role.doctor),
    ("nurse@demo.test", "Sister Anna van Wyk", Role.nurse),
    ("billing@demo.test", "Lerato Khumalo", Role.billing_admin),
    ("manager@demo.test", "Johan Botha", Role.practice_manager),
]

TARIFFS = [
    ("0190", "GP consultation, level 1", 450),
    ("0191", "GP consultation, level 2", 620),
    ("0192", "GP consultation, level 3", 850),
    ("0308", "Injection", 120),
    ("0382", "Blood glucose test", 90),
    ("0436", "Wound dressing", 180),
]


def _local(day: date, hh: int, mm: int = 0) -> datetime:
    tz = ZoneInfo(get_settings().practice_timezone)
    return datetime.combine(day, time(hh, mm), tzinfo=tz).astimezone(timezone.utc)


def wipe(db) -> None:
    for table in reversed(Base.metadata.sorted_tables):
        if table.name != "alembic_version":
            db.execute(table.delete())
    db.commit()


def run(reset: bool = False) -> None:
    if not get_settings().is_demo:
        sys.exit("Demo people and passwords are never added with ENVIRONMENT=production.")
    if engine.url.get_backend_name() == "sqlite":
        prepare_sqlite()
    db = SessionLocal()
    if reset:
        wipe(db)
    elif db.query(Practice).first():
        # Keep the data, but bring the demo logins' password up to date.
        for u in db.query(StaffUser).filter(StaffUser.email.like("%@demo.test")):
            u.password_hash = hash_password(DEMO_PASSWORD)
        db.commit()
        print(f"Already seeded. Demo staff passwords set to {DEMO_PASSWORD}.")
        print("Run `python -m app.seed --reset` to start again.")
        return

    practice = Practice(id=DEMO_PRACTICE_ID, name="Jacaranda Family Practice", bhf_practice_number="0000000",
                        address="12 Church Street, Hatfield, Pretoria, 0083", phone="012 000 0000",
                        email="rooms@demo.test")
    db.add(practice)
    db.flush()
    pid = practice.id

    users = {}
    for email, name, role in STAFF:
        u = StaffUser(practice_id=pid, email=email, full_name=name, role=role,
                      password_hash=hash_password(DEMO_PASSWORD))
        db.add(u)
        users[email] = u
    db.flush()
    dr1, dr2 = users["doctor@demo.test"], users["doctor2@demo.test"]
    # Demo registration numbers (not real) so prescriptions and sick notes print in full.
    dr1.hpcsa_number, dr1.qualification = "MP0000001", "MBChB"
    dr2.hpcsa_number, dr2.qualification = "MP0000002", "MBChB, DipPEC(SA)"

    # Dr Patel: weekdays 08:00-17:00. Dr Dlamini: weekdays 08:00-13:00 and Saturday mornings.
    for wd in range(5):
        db.add(PractitionerSchedule(practice_id=pid, practitioner_id=dr1.id, weekday=wd,
                                    start_time=time(8), end_time=time(17), slot_minutes=15))
        db.add(PractitionerSchedule(practice_id=pid, practitioner_id=dr2.id, weekday=wd,
                                    start_time=time(8), end_time=time(13), slot_minutes=20))
    db.add(PractitionerSchedule(practice_id=pid, practitioner_id=dr2.id, weekday=5,
                                start_time=time(8), end_time=time(12), slot_minutes=20))
    # Demo prices only. Load your real practice tariffs before going live.
    for code, desc, rands in TARIFFS:
        db.add(Tariff(practice_id=pid, code=code, description=desc, amount_cents=rands * 100))

    def patient(first, last, dob, **kw):
        p = Patient(practice_id=pid, first_name=first, last_name=last, date_of_birth=dob,
                    popia_consent_at=datetime.now(timezone.utc), **kw)
        db.add(p)
        db.flush()
        return p

    sarah = patient("Sarah", "Naidoo", date(1990, 4, 12), id_number="9004120000081",
                    mobile_number="+27820000001", email="sarah@example.com",
                    contact_channel=ContactChannel.app, medical_aid_scheme="Sunrise Health",
                    medical_aid_plan="Classic", medical_aid_number="SH100200", dependant_code="00",
                    allergies=["Penicillin"], sex="female")
    lily = patient("Lily", "Naidoo", date(2018, 2, 3), guardian_patient_id=sarah.id,
                   contact_channel=ContactChannel.proxy, proxy_name="Sarah Naidoo",
                   proxy_mobile="+27820000001", proxy_relationship="Mother",
                   medical_aid_scheme="Sunrise Health", medical_aid_number="SH100200", dependant_code="02")
    # Joseph signs in to the patient app with his own number; messages still go to his daughter Grace.
    joseph = patient("Joseph", "Mahlangu", date(1948, 9, 2), id_number="4809020000083",
                     mobile_number="+27820000006", contact_channel=ContactChannel.proxy, proxy_name="Grace Mahlangu",
                     proxy_mobile="+27820000002", proxy_relationship="Daughter",
                     medical_aid_scheme="Karoo Medical Scheme", medical_aid_number="KM778899",
                     dependant_code="00", chronic_conditions=["Hypertension", "Type 2 diabetes"],
                     registered_by_staff=True, sex="male")
    thabo = patient("Thabo", "Nkosi", date(1985, 11, 20), id_number="8511200000084",
                    mobile_number="+27820000003", contact_channel=ContactChannel.sms)
    maria = patient("Maria", "Fourie", date(1972, 6, 15), id_number="7206150000085",
                    mobile_number="+27820000004", contact_channel=ContactChannel.whatsapp,
                    medical_aid_scheme="Sunrise Health", medical_aid_number="SH555123",
                    dependant_code="00", chronic_conditions=["Asthma"], allergies=["Aspirin"], sex="female")
    nomsa = patient("Nomsa", "Zulu", date(1999, 1, 30), id_number="9901300000086",
                    mobile_number="+27820000005", contact_channel=ContactChannel.app)
    pieter = patient("Pieter", "Smit", date(1961, 3, 8), id_number="6103080000087",
                     contact_channel=ContactChannel.in_person, registered_by_staff=True,
                     address="12 Kerk Street, Pretoria")

    # Reception has checked these medical aids against the card. Joseph's still
    # needs checking, so his visit shows in "Getting ready for visits" on the reception screen.
    for p in (sarah, lily, maria):
        p.medical_aid_verified_at = datetime.now(timezone.utc)
        p.medical_aid_verified_by = "Thandi Mokoena"

    tz = ZoneInfo(get_settings().practice_timezone)
    today = datetime.now(tz).date()

    def visit(p, doctor, when, status, src=BookingSource.reception, ctype="General consultation"):
        a = Appointment(practice_id=pid, patient_id=p.id, practitioner_id=doctor.id, starts_at=when,
                        status=status, source=src, reference=new_reference(),
                        consultation_type=ctype, duration_minutes=15)
        if status not in (AppointmentStatus.booked, AppointmentStatus.confirmed,
                          AppointmentStatus.cancelled, AppointmentStatus.no_show):
            a.checked_in_at = when - timedelta(minutes=10)
        db.add(a)
        db.flush()
        desk = users["reception@demo.test"].id
        audit.record(db, practice_id=pid, actor=f"patient:{p.id}" if src == BookingSource.patient_app else desk,
                     action="create", entity="appointment", entity_id=a.id)
        if a.checked_in_at:
            audit.record(db, practice_id=pid, actor=desk, action="check_in", entity="appointment", entity_id=a.id)
        return a

    def consult(p, doctor, appt, when, *, symptoms, diagnoses, procedures, vitals,
                rx=(), plan="", follow_up="", sick_days=None, notes="", bill_to=None, billing_note=""):
        c = Consultation(practice_id=pid, patient_id=p.id, appointment_id=appt.id if appt else None,
                         practitioner_id=doctor.id, status=ConsultationStatus.signed,
                         vitals=vitals, symptoms=symptoms, examination="", diagnoses=diagnoses,
                         procedures=procedures, prescriptions=list(rx), treatment_plan=plan,
                         follow_up=follow_up, sick_note_days=sick_days, signed_at=when,
                         signed_by=doctor.id, created_at=when, notes=notes,
                         bill_to=bill_to or ("medical_aid" if p.medical_aid_number else "private"),
                         billing_note=billing_note)
        c.patient_summary = build_patient_summary(c)
        db.add(c)
        db.flush()
        db.add(ConsultationVersion(consultation_id=c.id, version=1, edited_by=doctor.id,
                                   snapshot={"symptoms": symptoms}, edited_at=when))
        inv = draft_from_consultation(db, c)
        inv.created_at = when
        db.flush()
        return c, inv

    def approve(inv, when, paid_cents=0, method=PaymentMethod.card):
        inv.status, inv.approved_by, inv.approved_at = InvoiceStatus.approved, users["billing@demo.test"].id, when
        if paid_cents:
            inv.payments.append(Payment(practice_id=pid, amount_cents=paid_cents, method=method,
                                        received_by=users["reception@demo.test"].id, received_at=when))

    # --- history: earlier visits so the medical timeline isn't empty -------
    past = _local(today - timedelta(days=92), 10)
    _, inv = consult(joseph, dr1, None, past, symptoms="Routine chronic review",
                     diagnoses=[{"code": "I10", "description": "Essential (primary) hypertension"},
                                {"code": "E11.9", "description": "Type 2 diabetes mellitus without complications"}],
                     procedures=[{"code": "0191", "description": "GP consultation, level 2", "quantity": 1},
                                 {"code": "0382", "description": "Blood glucose test", "quantity": 1}],
                     vitals={"bp_systolic": 148, "bp_diastolic": 92, "pulse": 78, "glucose_mmol": 8.4},
                     rx=[{"medicine": "Amlodipine 5mg", "dose": "1 daily", "instructions": "3 months"},
                         {"medicine": "Metformin 500mg", "dose": "1 twice daily", "instructions": "3 months"}],
                     plan="Continue meds, reduce salt", follow_up="3 months")
    approve(inv, past, paid_cents=71000, method=PaymentMethod.medical_aid)
    inv.claim_status = "paid"

    past2 = _local(today - timedelta(days=40), 15)
    _, inv = consult(maria, dr2, None, past2, symptoms="Wheezing at night for a week",
                     diagnoses=[{"code": "J45.9", "description": "Asthma, unspecified"}],
                     procedures=[{"code": "0190", "description": "GP consultation, level 1", "quantity": 1}],
                     vitals={"pulse": 92, "spo2": 95, "resp_rate": 20},
                     rx=[{"medicine": "Budesonide inhaler 200mcg", "dose": "2 puffs twice daily", "instructions": ""}])
    approve(inv, past2)  # outstanding, 40 days old

    # --- blood and radiology results ----------------------------------------
    def lab(p, panel, taken, values, *, released=None, note="", reviewed=True, provider="Lancet"):
        rows = []
        for code, value in values:
            a = results_catalogue.analyte(code)
            low, high = results_catalogue.default_range(a, p.sex)
            rows.append({"code": code, "name": a.name, "value": value, "unit": a.unit, "low": low, "high": high,
                         "flag": results_catalogue.flag(value, low, high, code)})
        flags = {r["flag"] for r in rows}
        finding = "urgent" if flags & {"LL", "HH"} else "abnormal" if flags & {"L", "H"} else "normal"
        when = _local(taken, 9)
        db.add(PatientResult(practice_id=pid, patient_id=p.id, kind=ResultKind.lab, taken_on=taken,
                             provider=provider, panel=panel, values=rows, finding=finding, entered_by=dr1.id,
                             reviewed_by=dr1.id if reviewed else None, reviewed_at=when if reviewed else None,
                             released_at=when if released else None, patient_flag=released, patient_note=note,
                             created_at=when))

    lab(joseph, "Diabetes", today - timedelta(days=95), [("hba1c", 8.1), ("fgluc", 9.2)])
    lab(joseph, "Diabetes", today - timedelta(days=3), [("hba1c", 7.2), ("fgluc", 7.4)], reviewed=False)
    lab(joseph, "U&E (kidney function)", today - timedelta(days=3),
        [("na", 139), ("k", 5.4), ("urea", 8.0), ("creat", 118), ("egfr", 52)], reviewed=False)
    lab(sarah, "FBC (full blood count)", today - timedelta(days=10),
        [("hb", 11.2), ("wcc", 6.4), ("plt", 260), ("mcv", 76)], released="no_action", provider="PathCare",
        note="Your iron is a little low. Please take the iron tablets for 3 months and we'll check again.")
    db.add(PatientResult(practice_id=pid, patient_id=maria.id, kind=ResultKind.radiology,
                         taken_on=today - timedelta(days=38), provider="Jacaranda Radiology",
                         modality="X-ray", body_region="Chest", laterality="Not applicable",
                         radiologist="Dr P. Botha", finding="normal",
                         impression="Clear lungs. No sign of infection. Heart size normal.",
                         report="PA chest radiograph. Lungs clear, no consolidation or effusion. "
                                "Cardiomediastinal contour normal. Bones intact.",
                         entered_by=dr2.id, reviewed_by=dr2.id, reviewed_at=_local(today - timedelta(days=37), 9),
                         released_at=_local(today - timedelta(days=37), 9), patient_flag="normal",
                         patient_note="Your chest X-ray is clear.", created_at=_local(today - timedelta(days=38), 9)))
    inv.claim_status = "rejected"

    past3 = _local(today - timedelta(days=12), 9)
    _, inv = consult(thabo, dr1, None, past3, symptoms="Sore throat, fever 2 days",
                     diagnoses=[{"code": "J03.9", "description": "Acute tonsillitis, unspecified"}],
                     procedures=[{"code": "0190", "description": "GP consultation, level 1", "quantity": 1}],
                     vitals={"temperature_c": 38.4, "pulse": 96}, sick_days=2,
                     rx=[{"medicine": "Amoxicillin 500mg", "dose": "1 three times daily", "instructions": "5 days"}])
    approve(inv, past3, paid_cents=20000, method=PaymentMethod.cash)  # part paid

    # --- today: a realistic day sheet ----------------------------------------
    a = visit(maria, dr1, _local(today, 8), AppointmentStatus.completed, ctype="Chronic review")
    _, inv = consult(maria, dr1, a, _local(today, 8, 20), symptoms="Asthma review, well controlled",
                     diagnoses=[{"code": "J45.9", "description": "Asthma, unspecified"}],
                     procedures=[{"code": "0191", "description": "GP consultation, level 2", "quantity": 1}],
                     vitals={"pulse": 80, "spo2": 98}, follow_up="6 months",
                     notes="Well controlled on budesonide. No night symptoms. Inhaler technique good.")
    approve(inv, _local(today, 8, 30), paid_cents=62000, method=PaymentMethod.card)

    a = visit(nomsa, dr1, _local(today, 8, 30), AppointmentStatus.completed, src=BookingSource.patient_app)
    consult(nomsa, dr1, a, _local(today, 8, 45), symptoms="Headache and runny nose",
            diagnoses=[{"code": "J06.9", "description": "Acute upper respiratory infection, unspecified"}],
            procedures=[{"code": "0190", "description": "GP consultation, level 1", "quantity": 1}],
            vitals={"temperature_c": 37.6}, sick_days=1, plan="Rest, fluids and paracetamol for the headache.",
            notes="Viral URTI. Throat mildly red, chest clear. No antibiotics needed.",
            billing_note="Private patient, pays at the desk.")  # invoice left as a draft for reception

    # Sarah hasn't arrived yet, so she can check in from the phone app.
    visit(sarah, dr1, _local(today, 9), AppointmentStatus.booked, src=BookingSource.patient_app)
    # Joseph has seen the nurse; his vitals are waiting for the doctor.
    a = visit(joseph, dr1, _local(today, 9, 15), AppointmentStatus.ready_for_doctor, ctype="Chronic review")
    a.called_at, a.called_to, a.called_by_name = _local(today, 9, 20), "nurse", "Sister Anna van Wyk"
    a.called_room = "the nurse's room"
    db.add(Consultation(practice_id=pid, patient_id=joseph.id, appointment_id=a.id, practitioner_id=dr1.id,
                        vitals={"bp_systolic": 152, "bp_diastolic": 94, "pulse": 76, "glucose_mmol": 7.9,
                                "weight_kg": 81}, symptoms="Chronic review. Some dizziness when standing.",
                        created_at=_local(today, 9, 22)))
    visit(thabo, dr2, _local(today, 9, 20), AppointmentStatus.checked_in, ctype="Follow-up")
    visit(pieter, dr2, _local(today, 10), AppointmentStatus.booked, src=BookingSource.phone_call)
    visit(lily, dr1, _local(today, 11), AppointmentStatus.booked, src=BookingSource.patient_app)
    visit(nomsa, dr2, _local(today - timedelta(days=3), 11), AppointmentStatus.no_show)
    visit(sarah, dr1, _local(today + timedelta(days=7), 14), AppointmentStatus.booked, src=BookingSource.patient_app)

    seed_before_visit.add(db, pid, dr1, thabo, pieter, today)

    # Dr Dlamini takes a day off when Nomsa is already booked, so her booking must move.
    off = next(d for d in (today + timedelta(days=n) for n in range(3, 8)) if d.weekday() < 5)
    visit(nomsa, dr2, _local(off, 10), AppointmentStatus.booked, src=BookingSource.patient_app)
    db.add(DayOff(practice_id=pid, practitioner_id=dr2.id, first_day=off, last_day=off, reason="Family event"))

    # --- the work queue: some opened by the system, some by people -----------
    now = datetime.now(timezone.utc)
    db.flush()
    for r in db.query(PatientResult).filter(PatientResult.reviewed_at.is_(None)):
        open_task(db, pid, "result_review", f"Review {r.title} for Joseph Mahlangu", role="doctor",
                  dedupe_key=f"result_review:{r.id}", patient_id=r.patient_id, related=("result", r.id),
                  due_at=now + timedelta(hours=20), link=f"/patients/{r.patient_id}#results",
                  created_by=users["nurse@demo.test"].id)
    open_task(db, pid, "clinical", "Phone Joseph Mahlangu about feeling dizzy", role="nurse", priority="high",
              detail="He felt dizzy when standing. Ask if it is better and check he takes his tablets in the morning.",
              patient_id=joseph.id, due_at=now + timedelta(hours=4), created_by=dr1.id)
    open_task(db, pid, "general", "Order more flu vaccines", role="nurse", detail="Four doses left in the fridge.",
              due_at=now + timedelta(days=2), created_by=users["manager@demo.test"].id)
    open_task(db, pid, "general", "Phone Pieter Smit about parking for his wheelchair", role="receptionist",
              patient_id=pieter.id, due_at=now + timedelta(hours=1), created_by=users["reception@demo.test"].id)
    open_task(db, pid, "collect_payment", "Arrange payment with Thabo Nkosi", role="billing_admin", priority="high",
              detail="He paid part of his last account in cash.", patient_id=thabo.id, due_at=now + timedelta(days=1),
              link="/billing", created_by=users["manager@demo.test"].id)
    demo_claims(db, doctor=dr1, billing=users["billing@demo.test"], sarah=sarah, lily=lily, maria=maria, joseph=joseph,
                consult=consult, approve=approve, today=today)
    seed_visit_flow.add(db, pid, [dr1, dr2], [pieter, thabo, nomsa], waiting=thabo, arriving=pieter, referred=maria,
                        today=today)
    db.commit()
    seed_checkout.add(db, dr1, joseph, maria, thabo, today)
    sweep_tasks(db)
    readiness.run(db)

    for p, title, body, kind, ago in (
        (sarah, "Appointment booked", f"Your appointment is booked for {today + timedelta(days=7):%a %d %b} at 14:00.", "appointment", 4),
        (sarah, "Your test results are ready", "Your test results are ready. Sign in to the practice app or website to see them, or ask at reception.", "results", 9),
        (lily, "Appointment booked", f"Your appointment is booked for {today:%a %d %b} at 11:00.", "appointment", 2),
    ):
        db.add(OutboundMessage(practice_id=pid, patient_id=p.id, channel=ContactChannel.app, to="1 device(s)", title=title,
                               body=body, data={"type": kind}, status="sent", created_at=now - timedelta(days=ago)))
    db.add(OutboundMessage(practice_id=pid, patient_id=pieter.id, channel=ContactChannel.in_person, title="Appointment booked",
                           body=f"Your appointment is booked for {today:%a %d %b} at 10:00. Show this slip or your ID at reception.",
                           data={"type": "appointment"}, status="print_at_reception", created_at=now - timedelta(days=1)))
    db.commit()
    add_conversations(db, practice, users, sarah=sarah, lily=lily, thabo=thabo, maria=maria, nomsa=nomsa)
    print(f"Seeded {practice.name} ({practice.id})")
    print(f"Staff sign-ins (password for all: {DEMO_PASSWORD}):")
    for email, name, role in STAFF:
        print(f"  {role.value:<17} {email:<22} {name}")
    print("Patient app / portal sign-ins (code shows as a notification and in this window):")
    print("  082 000 0001  Sarah Naidoo (also books for her daughter Lily)")
    print("  082 000 0003  Thabo Nkosi")
    print("  082 000 0004  Maria Fourie")
    print("  082 000 0005  Nomsa Zulu")
    print("  082 000 0006  Joseph Mahlangu (seeing the doctor today)")
    print("Kiosk check-in without a phone: Pieter Smit, ID 6103080000087, born 1961-03-08")


if __name__ == "__main__":
    run(reset="--reset" in sys.argv)
