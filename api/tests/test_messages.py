"""Messages reach patients by notification, their usual channel or paper, and stay readable."""

import io
import json
import urllib.error
from datetime import date

import pytest

from app import notifications
from app.config import get_settings
from app.models import ContactChannel, OutboundMessage, Patient, PatientDevice, Role, StaffDevice, StaffUser
from app.notifications import notify_patient, notify_staff, send_to_patient

from .conftest import login, make_practice, make_staff, patient_token
from .test_clinical_billing import soon

TOKEN = "ExponentPushToken[sarah-phone]"


class FakeExpo:
    """Stands in for Expo's push service."""

    def __init__(self):
        self.sent: list[dict] = []
        self.gone: set[str] = set()
        self.down = False

    def __call__(self, req, timeout):
        if self.down:
            raise urllib.error.URLError("no route")
        messages = json.loads(req.data)
        self.sent += messages
        tickets = [
            {"status": "error", "details": {"error": "DeviceNotRegistered"}}
            if m["to"] in self.gone
            else {"status": "ok", "id": "1"}
            for m in messages
        ]
        resp = io.BytesIO(json.dumps({"data": tickets}).encode())
        resp.status = 200
        return resp


@pytest.fixture()
def expo(monkeypatch):
    fake = FakeExpo()
    monkeypatch.setattr(get_settings(), "push_provider", "expo")
    monkeypatch.setattr(notifications.urllib.request, "urlopen", fake)
    monkeypatch.setattr(notifications, "_in_background", lambda fn: fn())
    return fake


def patient(db, practice, **kw):
    data = {
        "first_name": "Sarah",
        "last_name": "N",
        "date_of_birth": date(1990, 1, 1),
        "mobile_number": "+27820000001",
        "contact_channel": "app",
        **kw,
    }
    data["contact_channel"] = ContactChannel(data["contact_channel"])
    p = Patient(practice_id=practice.id, **data)
    db.add(p)
    db.flush()
    return p


def phone(db, p, token=TOKEN):
    db.add(PatientDevice(patient_id=p.id, push_token=token))
    db.commit()


def reload(db, msg):
    db.expire_all()
    return db.get(OutboundMessage, msg.id)


def test_a_notification_goes_out_only_once_the_change_is_saved(db_session, practice, expo):
    p = patient(db_session, practice)
    phone(db_session, p)
    m = notify_patient(db_session, p, "Your visit summary", "It's ready.", {"type": "visit_summary"})
    assert expo.sent == [] and m.status == "queued"
    db_session.commit()
    assert [(s["to"], s["title"], s["data"]) for s in expo.sent] == [
        (TOKEN, "Your visit summary", {"type": "visit_summary"})
    ]
    m = reload(db_session, m)
    assert (m.status, m.channel.value, m.title) == ("sent", "app", "Your visit summary")
    db_session.commit()
    assert len(expo.sent) == 1


def test_a_change_that_is_undone_tells_nobody(db_session, practice, expo):
    p = patient(db_session, practice)
    phone(db_session, p)
    send_to_patient(db_session, p, "Booked")
    db_session.rollback()
    db_session.commit()
    assert expo.sent == [] and db_session.query(OutboundMessage).count() == 0


def test_when_push_fails_the_usual_channel_is_used_and_the_message_stays(
    client, db_session, practice, expo, monkeypatch
):
    me, h = patient_token(client, practice, monkeypatch)
    phone(db_session, db_session.get(Patient, me["id"]))
    expo.down = True
    m = send_to_patient(db_session, db_session.get(Patient, me["id"]), "Your results are ready")
    db_session.commit()
    m = reload(db_session, m)
    assert (m.channel.value, m.to, m.status) == ("sms", "+27820000001", "sent")
    seen = client.get("/portal/notifications", headers=h).json()
    assert [(s["title"], s["body"]) for s in seen] == [("MediFlow", "Your results are ready")]


def test_phones_without_the_app_any_more_are_forgotten(db_session, practice, expo):
    p = patient(db_session, practice)
    phone(db_session, p)
    phone(db_session, p, "ExponentPushToken[old-phone]")
    expo.gone = {"ExponentPushToken[old-phone]"}
    m = send_to_patient(db_session, p, "Hello")
    db_session.commit()
    assert [d.push_token for d in db_session.query(PatientDevice)] == [TOKEN]
    assert reload(db_session, m).status == "sent"


def test_caregivers_and_paper_patients_still_get_their_messages(db_session, practice, expo):
    """Having the app too means an extra copy on the phone, never a missed message."""
    joseph = patient(
        db_session,
        practice,
        mobile_number="+27820000006",
        contact_channel="proxy",
        proxy_name="Grace",
        proxy_mobile="+27820000002",
    )
    pieter = patient(db_session, practice, mobile_number=None, contact_channel="in_person")
    phone(db_session, joseph)
    a, b = send_to_patient(db_session, joseph, "Booked"), send_to_patient(db_session, pieter, "Booked")
    db_session.commit()
    assert (a.channel.value, a.to, a.status) == ("proxy", "+27820000002", "sent")
    assert b.status == "print_at_reception"
    assert [s["to"] for s in expo.sent] == [TOKEN]


def test_a_childs_message_goes_to_the_parents_phone(db_session, practice, expo):
    sarah = patient(db_session, practice)
    phone(db_session, sarah)
    lily = patient(
        db_session,
        practice,
        first_name="Lily",
        mobile_number=None,
        guardian_patient_id=sarah.id,
        contact_channel="proxy",
        proxy_mobile="+27820000001",
    )
    baby = patient(
        db_session,
        practice,
        first_name="Ben",
        mobile_number=None,
        guardian_patient_id=sarah.id,
        contact_channel="proxy",
        proxy_mobile="+27830000009",
    )  # his grandmother
    m = send_to_patient(db_session, lily, "Booked")
    g = send_to_patient(db_session, baby, "Booked")
    db_session.commit()
    assert reload(db_session, m).channel.value == "app" and m.patient_id == lily.id
    assert reload(db_session, g).to == "+27830000009"
    assert [s["to"] for s in expo.sent] == [TOKEN, TOKEN]


def test_messages_list_is_the_familys_and_never_shows_codes(client, db_session, practice, monkeypatch):
    me, h = patient_token(client, practice, monkeypatch)
    sarah = db_session.get(Patient, me["id"])
    lily = patient(
        db_session,
        practice,
        first_name="Lily",
        last_name="E",
        mobile_number=None,
        guardian_patient_id=sarah.id,
    )
    stranger = patient(db_session, practice, first_name="S", mobile_number="+27820000099")
    for p, body in ((sarah, "One"), (lily, "Two"), (stranger, "Secret")):
        send_to_patient(db_session, p, body)
        db_session.commit()
    seen = client.get("/portal/notifications", headers=h).json()
    assert [(s["patient_name"], s["body"]) for s in seen] == [("Lily E", "Two"), ("Sarah Example", "One")]
    assert db_session.query(OutboundMessage).filter(OutboundMessage.body.contains("123456")).count() == 1
    for i in range(60):
        send_to_patient(db_session, sarah, f"Message {i}")
    db_session.commit()
    assert len(client.get("/portal/notifications", headers=h).json()) == 50


def test_staff_phones(client, db_session, practice, expo):
    make_staff(db_session, practice, "doc@a.test", Role.doctor)
    make_staff(db_session, practice, "nurse@a.test", Role.nurse)
    doc = db_session.query(StaffUser).filter_by(email="doc@a.test").one()
    nurse = db_session.query(StaffUser).filter_by(email="nurse@a.test").one()
    h, n = login(client, "doc@a.test"), login(client, "nurse@a.test")
    dev = {"push_token": "ExponentPushToken[staff-one]", "platform": "ios"}
    assert client.post("/staff-devices", json=dev).status_code == 401
    assert client.post("/staff-devices", json=dev, headers=h).status_code == 204
    assert client.post("/staff-devices", json=dev, headers=h).status_code == 204
    assert notify_staff(db_session, [doc.id, nurse.id], "Overdue", "2 tasks") == 1
    assert expo.sent == []
    db_session.commit()
    assert [s["to"] for s in expo.sent] == ["ExponentPushToken[staff-one]"]
    # The nurse signs in on the same phone: it is hers now.
    client.post("/staff-devices", json=dev, headers=n)
    assert notify_staff(db_session, [doc.id], "x", "y") == 0
    client.post("/staff-devices/remove", json=dev, headers=h)  # not the doctor's to remove
    assert db_session.query(StaffDevice).count() == 1
    nurse.is_active = False
    db_session.commit()
    assert notify_staff(db_session, [nurse.id], "x", "y") == 0
    expo.gone = {dev["push_token"]}
    nurse.is_active = True
    db_session.commit()
    notify_staff(db_session, [nurse.id], "x", "y")
    db_session.commit()
    assert db_session.query(StaffDevice).count() == 0


def test_reception_prints_what_could_not_be_sent(client, db_session, practice, reception):
    pieter = {
        "first_name": "Pieter",
        "last_name": "Smit",
        "date_of_birth": "1961-03-08",
        "contact_channel": "in_person",
    }
    pid = client.post("/patients", json=pieter, headers=reception).json()["patient"]["id"]
    client.post("/appointments", json={"patient_id": pid, "starts_at": soon()}, headers=reception)
    todo = client.get("/messages/to-print", headers=reception).json()
    assert [m["patient_name"] for m in todo] == ["Pieter Smit"] and "booked" in todo[0]["body"]
    assert "http" not in todo[0]["body"]  # a link is no use on paper
    other = make_practice(db_session, "B")
    make_staff(db_session, other, "rec@b.test")
    b = login(client, "rec@b.test")
    assert client.get("/messages/to-print", headers=b).json() == []
    assert client.post(f"/messages/{todo[0]['id']}/printed", headers=b).status_code == 404
    for _ in range(2):
        assert client.post(f"/messages/{todo[0]['id']}/printed", headers=reception).status_code == 204
    assert client.get("/messages/to-print", headers=reception).json() == []
