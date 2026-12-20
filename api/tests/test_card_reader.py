import base64
from types import SimpleNamespace

import anthropic
import pytest

from app import card_reader
from app.card_reader import CardReaderUnavailable, _Card, _normalise

from .conftest import patient_token

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
B64 = base64.b64encode(JPEG).decode()
PATIENT = {"first_name": "Joseph", "last_name": "Sample", "date_of_birth": "1948-09-02"}


def card(**kw):
    base = dict(is_medical_aid_card=True, medical_aid_scheme=None, medical_aid_plan=None,
                medical_aid_number=None, dependant_code=None, member_name=None)
    return _Card(**{**base, **kw})


def fake_claude(monkeypatch, parsed, stop_reason="end_turn"):
    calls = []

    class Messages:
        def parse(self, **kw):
            calls.append(kw)
            return SimpleNamespace(parsed_output=parsed, stop_reason=stop_reason)

    client = SimpleNamespace(beta=SimpleNamespace(messages=Messages()))
    monkeypatch.setattr(card_reader, "_client", lambda: client)
    return calls


def test_normalise_matches_known_schemes_and_cleans_numbers():
    out = _normalise(card(medical_aid_scheme="discovery health", medical_aid_number="12 345 678",
                          dependant_code="1", medical_aid_plan=" Classic Saver "))
    assert out.medical_aid_scheme == "Discovery Health"
    assert out.medical_aid_number == "12345678"
    assert out.dependant_code == "01"
    assert out.medical_aid_plan == "Classic Saver"
    assert _normalise(card(dependant_code="main")).dependant_code is None


def test_patient_scans_card_from_details_and_gets_fields(client, practice, monkeypatch):
    calls = fake_claude(monkeypatch, card(medical_aid_scheme="Bonitas", medical_aid_plan="BonEssential",
                                          medical_aid_number="99887766", dependant_code="00"))
    me, h = patient_token(client, practice, monkeypatch)
    r = client.post("/portal/medical-aid-card", headers=h, json={"data_base64": B64})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["details"]["medical_aid_scheme"] == "Bonitas"
    assert body["details"]["medical_aid_number"] == "99887766"
    assert body["document"]["kind"] == "medical_aid_card" and body["document"]["title"] == "Front"
    # The photo went to Claude as an image, and nothing on the patient changed yet.
    assert calls[0]["model"] == "claude-opus-5-5"
    assert calls[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"
    assert client.get("/portal/me", headers=h).json()["medical_aid_number"] is None


def test_staff_scan_card_fills_details(client, reception, monkeypatch):
    fake_claude(monkeypatch, card(medical_aid_scheme="GEMS", medical_aid_number="0011"))
    pid = client.post("/patients", json=PATIENT, headers=reception).json()["patient"]["id"]
    r = client.post(f"/patients/{pid}/medical-aid-card", headers=reception,
                    json={"data_base64": B64, "side": "Back"})
    assert r.status_code == 201
    assert r.json()["details"]["medical_aid_scheme"] == "GEMS"
    assert r.json()["document"]["title"] == "Back"


def test_not_a_card_still_saves_the_photo(client, practice, monkeypatch):
    fake_claude(monkeypatch, card(is_medical_aid_card=False))
    _, h = patient_token(client, practice, monkeypatch)
    r = client.post("/portal/medical-aid-card", headers=h, json={"data_base64": B64})
    assert r.status_code == 201 and r.json()["details"] is None
    assert "couldn't be read" in r.json()["message"]
    assert len(client.get("/portal/documents", headers=h).json()) == 1


@pytest.mark.parametrize("error", ["auth", "off"])
def test_reader_not_set_up_still_saves_the_photo(client, practice, monkeypatch, error):
    if error == "off":
        monkeypatch.setattr(card_reader, "get_settings",
                            lambda: SimpleNamespace(card_reader="off", anthropic_api_key=None))
    else:
        class Messages:
            def parse(self, **kw):
                raise anthropic.AuthenticationError("no key", response=SimpleNamespace(
                    status_code=401, headers={}, request=None), body=None)
        monkeypatch.setattr(card_reader, "_client",
                            lambda: SimpleNamespace(beta=SimpleNamespace(messages=Messages())))
    _, h = patient_token(client, practice, monkeypatch)
    r = client.post("/portal/medical-aid-card", headers=h, json={"data_base64": B64})
    assert r.status_code == 201 and r.json()["details"] is None
    assert "type the details" in r.json()["message"]


def test_read_card_raises_unavailable_when_off(monkeypatch):
    monkeypatch.setattr(card_reader, "get_settings", lambda: SimpleNamespace(card_reader="off"))
    with pytest.raises(CardReaderUnavailable):
        card_reader.read_card(JPEG, "image/jpeg")
