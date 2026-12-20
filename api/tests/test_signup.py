"""Patients create their own account on the phone: confirm the number with a
code, then details, medical aid (card photo read for them), and consent."""

import base64

from app.models import Patient, PatientDocument
from app.routers import portal

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
CARD = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()

DETAILS = {"first_name": "Ayanda", "last_name": "Mokoena", "date_of_birth": "1992-07-15",
           "id_number": "9207150000088", "sex": "female", "email": "ayanda@example.com",
           "contact_channel": "app", "medical_aid_scheme": "Discovery Health", "medical_aid_plan": "Classic",
           "medical_aid_number": "123456789", "dependant_code": "01",
           "main_member_name": "Sipho Mokoena", "main_member_id_number": "8801010000080",
           "allergies": ["Penicillin"], "proxy_name": "Sipho Mokoena", "proxy_mobile": "0821112222",
           "proxy_relationship": "Spouse", "popia_consent": True,
           "card_images": [{"side": "Front", "data_base64": CARD}, {"side": "Back", "data_base64": CARD}]}


def signup_token(client, practice, monkeypatch, mobile="0831234567"):
    monkeypatch.setattr(portal, "generate_code", lambda: "654321")
    r = client.post("/portal/signup/request-code", json={"practice_id": practice.id, "mobile_number": mobile})
    assert r.status_code == 202
    assert r.json()["dev_code"] == "654321"  # demo mode shows the code, so any new number works
    r = client.post("/portal/signup/verify", json={"practice_id": practice.id, "mobile_number": mobile,
                                                   "code": "654321"})
    assert r.status_code == 200, r.text
    return r.json()


def test_new_patient_signs_up_on_the_phone(client, db_session, practice, monkeypatch):
    v = signup_token(client, practice, monkeypatch)
    assert v["existing"] is False and v["signup_token"]
    st = {"Authorization": f"Bearer {v['signup_token']}"}

    # The sign-up token can't be used as a patient sign-in.
    assert client.get("/portal/me", headers=st).status_code == 401

    # Consent is required.
    r = client.post("/portal/signup/complete", headers=st, json={**DETAILS, "popia_consent": False})
    assert r.status_code == 422

    r = client.post("/portal/signup/complete", headers=st, json=DETAILS)
    assert r.status_code == 201, r.text
    ph = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = client.get("/portal/me", headers=ph).json()
    assert me["mobile_number"] == "+27831234567" and me["medical_aid_number"] == "123456789"
    assert me["main_member_name"] == "Sipho Mokoena" and me["proxy_mobile"] == "+27821112222"
    p = db_session.get(Patient, me["id"])
    assert p.popia_consent_at is not None and not p.registered_by_staff
    assert p.medical_aid_verified_at is None  # reception still checks the card
    cards = db_session.query(PatientDocument).filter_by(patient_id=p.id, kind="medical_aid_card").all()
    assert sorted(c.title for c in cards) == ["Back", "Front"]

    # The token is spent: it can't make a second account.
    assert client.post("/portal/signup/complete", headers=st, json=DETAILS).status_code == 409

    # And the new patient can now sign in normally with their number.
    client.post("/portal/login/request-code",
                json={"practice_id": practice.id, "mobile_number": "0831234567"})
    r = client.post("/portal/login/verify", json={"practice_id": practice.id, "mobile_number": "083 123 4567",
                                                  "code": "654321"})
    assert r.status_code == 200


def test_existing_number_is_just_signed_in(client, db_session, practice, monkeypatch):
    first = signup_token(client, practice, monkeypatch)
    client.post("/portal/signup/complete", headers={"Authorization": f"Bearer {first['signup_token']}"},
                json=DETAILS)
    again = signup_token(client, practice, monkeypatch)
    assert again["existing"] is True and again["access_token"]
    assert db_session.query(Patient).count() == 1


def test_wrong_code_and_card_reading(client, practice, monkeypatch):
    monkeypatch.setattr(portal, "generate_code", lambda: "111111")
    client.post("/portal/signup/request-code",
                json={"practice_id": practice.id, "mobile_number": "0839990000"})
    r = client.post("/portal/signup/verify", json={"practice_id": practice.id, "mobile_number": "0839990000",
                                                   "code": "222222"})
    assert r.status_code == 401
    v = client.post("/portal/signup/verify", json={"practice_id": practice.id, "mobile_number": "0839990000",
                                                   "code": "111111"}).json()
    # Reading the card during sign-up fills in the form and never blocks it.
    from app.schemas import CardDetailsOut
    monkeypatch.setattr("app.card_reader.read_card", lambda data, mime: CardDetailsOut(
        medical_aid_scheme="Bonitas", medical_aid_number="777"))
    r = client.post("/portal/signup/read-card", headers={"Authorization": f"Bearer {v['signup_token']}"},
                    json={"data_base64": CARD, "side": "Front"})
    assert r.status_code == 200 and r.json()["details"]["medical_aid_scheme"] == "Bonitas"
