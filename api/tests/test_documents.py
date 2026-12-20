import base64

from app.models import AuditLog, PatientDocument, Role

from .conftest import login, make_practice, make_staff, patient_token

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.4\n%fake\n"
PATIENT = {"first_name": "Joseph", "last_name": "Sample", "date_of_birth": "1948-09-02"}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def new_patient(client, headers):
    return client.post("/patients", json=PATIENT, headers=headers).json()["patient"]["id"]


def test_reception_scans_medical_aid_card_and_opens_it(client, reception, db_session):
    pid = new_patient(client, reception)
    r = client.post(f"/patients/{pid}/documents", headers=reception,
                    json={"kind": "medical_aid_card", "title": "Front",
                          "data_base64": "data:image/jpeg;base64," + b64(JPEG)})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["content_type"] == "image/jpeg" and doc["can_open"] is True
    listed = client.get(f"/patients/{pid}/documents", headers=reception).json()
    assert [d["id"] for d in listed] == [doc["id"]]
    f = client.get(f"/documents/{doc['id']}/file", headers=reception)
    assert f.status_code == 200 and f.content == JPEG
    assert f.headers["content-type"] == "image/jpeg"
    assert f.headers["cache-control"] == "no-store"
    views = db_session.query(AuditLog).filter_by(entity="document", action="view").count()
    assert views == 1


def test_file_type_comes_from_the_bytes_not_the_label(client, reception):
    pid = new_patient(client, reception)
    html = b64(b"<html><script>alert(1)</script></html>")
    r = client.post(f"/patients/{pid}/documents", headers=reception,
                    json={"kind": "sick_note", "data_base64": "data:image/png;base64," + html})
    assert r.status_code == 415
    r = client.post(f"/patients/{pid}/documents", headers=reception,
                    json={"kind": "sick_note", "data_base64": b64(PDF)})
    assert r.json()["content_type"] == "application/pdf"


def test_sick_note_dates_must_make_sense(client, reception):
    pid = new_patient(client, reception)
    body = {"kind": "sick_note", "data_base64": b64(JPEG), "covers_from": "2026-12-10",
            "covers_to": "2026-12-08"}
    assert client.post(f"/patients/{pid}/documents", headers=reception, json=body).status_code == 422
    body["covers_to"] = "2026-12-12"
    r = client.post(f"/patients/{pid}/documents", headers=reception, json=body)
    assert r.json()["covers_from"] == "2026-12-10" and r.json()["covers_to"] == "2026-12-12"


def test_reception_can_scan_but_not_open_prescriptions(client, db_session, practice, reception):
    make_staff(db_session, practice, "doc@a.test", Role.doctor)
    doctor = login(client, "doc@a.test")
    pid = new_patient(client, reception)
    r = client.post(f"/patients/{pid}/documents", headers=reception,
                    json={"kind": "prescription", "data_base64": b64(JPEG)})
    assert r.status_code == 201 and r.json()["can_open"] is False
    assert client.get(f"/documents/{r.json()['id']}/file", headers=reception).status_code == 403
    assert client.get(f"/documents/{r.json()['id']}/file", headers=doctor).status_code == 200


def test_billing_sees_only_medical_aid_cards(client, db_session, practice, reception):
    make_staff(db_session, practice, "bill@a.test", Role.billing_admin)
    billing = login(client, "bill@a.test")
    pid = new_patient(client, reception)
    for kind in ("medical_aid_card", "sick_note", "prescription"):
        client.post(f"/patients/{pid}/documents", headers=reception,
                    json={"kind": kind, "data_base64": b64(JPEG)})
    listed = client.get(f"/patients/{pid}/documents", headers=billing).json()
    assert [d["kind"] for d in listed] == ["medical_aid_card"]
    r = client.post(f"/patients/{pid}/documents", headers=billing,
                    json={"kind": "medical_aid_card", "data_base64": b64(JPEG)})
    assert r.status_code == 403


def test_other_practices_cannot_see_documents(client, db_session, reception):
    pid = new_patient(client, reception)
    doc = client.post(f"/patients/{pid}/documents", headers=reception,
                      json={"kind": "sick_note", "data_base64": b64(JPEG)}).json()
    other = make_practice(db_session, "Practice B")
    make_staff(db_session, other, "rec@b.test")
    h = login(client, "rec@b.test")
    assert client.get(f"/documents/{doc['id']}/file", headers=h).status_code == 404
    assert client.get(f"/patients/{pid}/documents", headers=h).status_code == 404


def test_removed_documents_are_hidden_but_kept(client, reception, db_session):
    pid = new_patient(client, reception)
    doc = client.post(f"/patients/{pid}/documents", headers=reception,
                      json={"kind": "sick_note", "data_base64": b64(JPEG)}).json()
    assert client.post(f"/documents/{doc['id']}/remove", headers=reception,
                       json={"reason": "Wrong patient"}).status_code == 204
    assert client.get(f"/patients/{pid}/documents", headers=reception).json() == []
    assert client.get(f"/documents/{doc['id']}/file", headers=reception).status_code == 404
    kept = db_session.get(PatientDocument, doc["id"])
    assert kept.removed_reason == "Wrong patient" and kept.content == JPEG


def test_patient_scans_and_shares_own_documents(client, practice, monkeypatch, reception):
    me, h = patient_token(client, practice, monkeypatch)
    r = client.post("/portal/documents", headers=h,
                    json={"kind": "medical_aid_card", "title": "Front", "data_base64": b64(JPEG)})
    assert r.status_code == 201
    # A sick note the practice scanned shows up for the patient to share.
    client.post(f"/patients/{me['id']}/documents", headers=reception,
                json={"kind": "sick_note", "data_base64": b64(PDF)})
    mine = client.get("/portal/documents", headers=h).json()
    assert sorted(d["kind"] for d in mine) == ["medical_aid_card", "sick_note"]
    sick = next(d for d in mine if d["kind"] == "sick_note")
    f = client.get(f"/portal/documents/{sick['id']}/file", headers=h)
    assert f.content == PDF and "sick-note-Sarah-Example" in f.headers["content-disposition"]
    # Patients can take back their own photo, but not the practice's scan.
    assert client.post(f"/portal/documents/{sick['id']}/remove", headers=h).status_code == 403
    assert client.post(f"/portal/documents/{r.json()['id']}/remove", headers=h).status_code == 204


def test_patients_cannot_reach_other_patients_documents(client, practice, monkeypatch, reception):
    _, h1 = patient_token(client, practice, monkeypatch)
    other = new_patient(client, reception)
    doc = client.post(f"/patients/{other}/documents", headers=reception,
                      json={"kind": "sick_note", "data_base64": b64(JPEG)}).json()
    assert client.get(f"/portal/documents/{doc['id']}/file", headers=h1).status_code == 404
    r = client.post("/portal/documents", headers=h1,
                    json={"kind": "sick_note", "data_base64": b64(JPEG), "for_patient_id": other})
    assert r.status_code == 403
