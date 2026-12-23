from datetime import datetime, timedelta, timezone

import pyotp

from app.models import OutboundMessage, Role
from app.routers import portal

from .conftest import add_all_day_schedule, make_practice, make_staff

PATIENT = {"first_name": "Joseph", "last_name": "Sample", "date_of_birth": "1948-09-02",
           "id_number": "4809020000000"}


def soon():
    # "Now", so the appointment is always on the practice's local today
    # (the kiosk only checks in today's bookings).
    return datetime.now(timezone.utc).isoformat()


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_login_rejects_wrong_password(client, db_session, practice):
    make_staff(db_session, practice, "x@a.test")
    r = client.post("/auth/login", json={"email": "x@a.test", "password": "nope"})
    assert r.status_code == 401


def test_mfa_required_when_enabled(client, db_session, practice):
    u = make_staff(db_session, practice, "doc@a.test", Role.doctor)
    u.mfa_secret = pyotp.random_base32()
    db_session.commit()
    body = {"email": "doc@a.test", "password": "pw-123456"}
    assert client.post("/auth/login", json=body).status_code == 401
    body["mfa_code"] = pyotp.TOTP(u.mfa_secret).now()
    assert client.post("/auth/login", json=body).status_code == 200


def test_endpoints_need_sign_in(client):
    assert client.get("/patients", params={"q": "jo"}).status_code == 401


def test_billing_admin_cannot_open_patient_records(client, db_session, practice):
    make_staff(db_session, practice, "bill@a.test", Role.billing_admin)
    tok = client.post("/auth/login", json={"email": "bill@a.test", "password": "pw-123456"})
    h = {"Authorization": f"Bearer {tok.json()['access_token']}"}
    assert client.post("/patients", json=PATIENT, headers=h).status_code == 403


def test_reception_registers_patient_without_phone_and_flags_duplicates(client, reception):
    body = {**PATIENT, "contact_channel": "in_person"}
    r = client.post("/patients", json=body, headers=reception)
    assert r.status_code == 201
    assert r.json()["patient"]["registered_by_staff"] is True
    assert r.json()["possible_duplicates"] == []
    r2 = client.post("/patients", json=body, headers=reception)
    assert len(r2.json()["possible_duplicates"]) == 1


def test_practices_cannot_see_each_others_patients(client, db_session, reception):
    pid = client.post("/patients", json=PATIENT, headers=reception).json()["patient"]["id"]
    other = make_practice(db_session, "Practice B")
    make_staff(db_session, other, "rec@b.test")
    tok = client.post("/auth/login", json={"email": "rec@b.test", "password": "pw-123456"})
    hb = {"Authorization": f"Bearer {tok.json()['access_token']}"}
    assert client.get(f"/patients/{pid}", headers=hb).status_code == 404
    assert client.get("/patients", params={"q": "joseph"}, headers=hb).json() == []


def test_no_phone_patient_gets_printed_card_not_sms(client, db_session, reception):
    pid = client.post("/patients", json={**PATIENT, "contact_channel": "in_person"},
                      headers=reception).json()["patient"]["id"]
    client.post("/appointments", json={"patient_id": pid, "starts_at": soon()}, headers=reception)
    msg = db_session.query(OutboundMessage).one()
    assert msg.status == "print_at_reception"
    assert msg.to is None


def test_proxy_patient_messages_go_to_caregiver(client, db_session, reception):
    body = {**PATIENT, "contact_channel": "proxy", "proxy_mobile": "082 555 0000"}
    pid = client.post("/patients", json=body, headers=reception).json()["patient"]["id"]
    client.post("/appointments", json={"patient_id": pid, "starts_at": soon()}, headers=reception)
    assert db_session.query(OutboundMessage).one().to == "+27825550000"


def test_kiosk_check_in_with_id_number_and_queue(client, reception, practice):
    pid = client.post("/patients", json=PATIENT, headers=reception).json()["patient"]["id"]
    client.post("/appointments", json={"patient_id": pid, "starts_at": soon()}, headers=reception)
    r = client.post("/checkin", json={"practice_id": practice.id, "id_number": PATIENT["id_number"],
                                      "date_of_birth": PATIENT["date_of_birth"]})
    assert r.status_code == 200
    assert r.json() == {**r.json(), "first_name": "Joseph", "queue_position": 1,
                        "estimated_wait_minutes": 0}
    q = client.get("/appointments/queue", headers=reception).json()
    assert [e["patient_name"] for e in q] == ["Joseph Sample"]


def test_kiosk_check_in_with_reference(client, reception, practice):
    pid = client.post("/patients", json=PATIENT, headers=reception).json()["patient"]["id"]
    ref = client.post("/appointments", json={"patient_id": pid, "starts_at": soon()},
                      headers=reception).json()["reference"]
    r = client.post("/checkin", json={"practice_id": practice.id, "reference": ref.lower()})
    assert r.status_code == 200
    again = client.post("/checkin", json={"practice_id": practice.id, "reference": ref})
    assert again.status_code == 404


def test_walk_in_goes_straight_to_queue(client, reception):
    pid = client.post("/patients", json=PATIENT, headers=reception).json()["patient"]["id"]
    r = client.post("/appointments", json={"patient_id": pid, "starts_at": soon(),
                                           "source": "walk_in"}, headers=reception)
    assert r.json()["status"] == "checked_in"


def test_patient_self_register_sign_in_and_book_for_dependant(client, db_session, reception, practice,
                                                              monkeypatch):
    monkeypatch.setattr(portal, "generate_code", lambda: "123456")
    body = {"first_name": "Sarah", "last_name": "Example", "date_of_birth": "1990-04-12",
            "mobile_number": "082 000 0001", "contact_channel": "app"}
    r = client.post("/portal/register", params={"practice_id": practice.id}, json=body)
    assert r.status_code == 422  # consent required
    body["popia_consent"] = True
    me = client.post("/portal/register", params={"practice_id": practice.id}, json=body).json()

    # Reception adds her child as a dependant.
    child = client.post("/patients", json={"first_name": "Lily", "last_name": "Example",
                                           "date_of_birth": "2018-01-01",
                                           "guardian_patient_id": me["id"]},
                        headers=reception).json()["patient"]

    client.post("/portal/login/request-code",
                json={"practice_id": practice.id, "mobile_number": "+27820000001"})
    bad = client.post("/portal/login/verify", json={"practice_id": practice.id,
                                                    "mobile_number": "0820000001", "code": "000000"})
    assert bad.status_code == 401
    tok = client.post("/portal/login/verify", json={"practice_id": practice.id,
                                                    "mobile_number": "0820000001",
                                                    "code": "123456"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}

    assert [p["first_name"] for p in client.get("/portal/me/family", headers=h).json()] == ["Lily"]
    doctor = make_staff(db_session, practice, "doc@a.test", Role.doctor)
    add_all_day_schedule(db_session, practice, doctor)
    day = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
    slot = client.get("/portal/availability", params={"practitioner_id": doctor.id, "day": day},
                      headers=h).json()[0]
    appt = client.post("/portal/appointments", json={"starts_at": slot, "practitioner_id": doctor.id,
                                                     "for_patient_id": child["id"]}, headers=h)
    assert appt.status_code == 201
    assert len(client.get("/portal/appointments", headers=h).json()) == 1
    cancel = client.post(f"/portal/appointments/{appt.json()['id']}/cancel", headers=h)
    assert cancel.json()["status"] == "cancelled"

    # A patient token can't reach staff endpoints.
    assert client.get("/patients", params={"q": "sa"}, headers=h).status_code == 401


def test_patient_cannot_book_for_stranger(client, reception, practice, monkeypatch):
    monkeypatch.setattr(portal, "generate_code", lambda: "123456")
    stranger = client.post("/patients", json=PATIENT, headers=reception).json()["patient"]
    body = {"first_name": "Sarah", "last_name": "Example", "date_of_birth": "1990-04-12",
            "mobile_number": "0820000001", "popia_consent": True}
    client.post("/portal/register", params={"practice_id": practice.id}, json=body)
    client.post("/portal/login/request-code",
                json={"practice_id": practice.id, "mobile_number": "0820000001"})
    tok = client.post("/portal/login/verify", json={"practice_id": practice.id,
                                                    "mobile_number": "0820000001",
                                                    "code": "123456"}).json()["access_token"]
    r = client.post("/portal/appointments", json={"starts_at": soon(),
                                                  "for_patient_id": stranger["id"]},
                    headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403


def test_sign_in_code_goes_by_push_to_registered_phone(client, db_session, practice, monkeypatch):
    from app.notifications import PushResult
    from app.routers import portal as portal_mod
    pushed = []
    monkeypatch.setattr(portal_mod, "send_push",
                        lambda tokens, title, body, data=None:
                        pushed.append((tokens, data)) or PushResult(ok=bool(tokens)))
    monkeypatch.setattr(portal, "generate_code", lambda: "654321")
    body = {"first_name": "Sarah", "last_name": "Example", "date_of_birth": "1990-04-12",
            "mobile_number": "0820000001", "popia_consent": True}
    client.post("/portal/register", params={"practice_id": practice.id}, json=body)
    req = {"practice_id": practice.id, "mobile_number": "0820000001"}

    # First sign-in: no phone registered yet, so the code goes by SMS.
    r = client.post("/portal/login/request-code", json=req).json()
    assert r["dev_code"] == "654321"  # development mode only
    assert db_session.query(OutboundMessage).filter_by(channel="sms").count() == 1
    tok = client.post("/portal/login/verify", json={**req, "code": "654321"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.post("/portal/devices", json={"push_token": "ExponentPushToken[abc123xyz]",
                                                "platform": "android"}, headers=h).status_code == 204

    # Next time the code arrives as a push notification instead of SMS.
    client.post("/portal/login/request-code", json=req)
    assert pushed[-1] == (["ExponentPushToken[abc123xyz]"], {"type": "login_code", "code": "654321"})
    assert db_session.query(OutboundMessage).filter_by(channel="sms").count() == 1

    # Unknown numbers get the same answer and nothing is sent.
    r = client.post("/portal/login/request-code", json={**req, "mobile_number": "0829999999"}).json()
    assert r["dev_code"] is None

    client.post("/portal/devices/remove", json={"push_token": "ExponentPushToken[abc123xyz]"}, headers=h)
    client.post("/portal/login/request-code", json=req)
    assert db_session.query(OutboundMessage).filter_by(channel="sms").count() == 2


def test_dev_code_never_returned_in_production(client, practice, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "sms_provider", "clickatell")
    body = {"first_name": "Sarah", "last_name": "Example", "date_of_birth": "1990-04-12",
            "mobile_number": "0820000001", "popia_consent": True}
    client.post("/portal/register", params={"practice_id": practice.id}, json=body)
    r = client.post("/portal/login/request-code",
                    json={"practice_id": practice.id, "mobile_number": "0820000001"}).json()
    assert r["dev_code"] is None
