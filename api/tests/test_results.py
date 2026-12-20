import base64

from app.models import OutboundMessage, Role

from .conftest import login, make_staff, patient_token

PDF = b"%PDF-1.4\n%fake\n"
FBC = {"kind": "lab", "taken_on": "2026-12-10", "provider": "Lancet", "panel": "FBC (full blood count)",
       "values": [{"code": "hb", "value": 10.9}, {"code": "wcc", "value": 6.1},
                  {"code": "plt", "value": 35}]}


def _doctor(client, db_session, practice, email="doc@a.test"):
    make_staff(db_session, practice, email, Role.doctor)
    return login(client, email)


def _patient(client, headers, **extra):
    body = {"first_name": "Thandi", "last_name": "Test", "date_of_birth": "1980-01-01", **extra}
    return client.post("/patients", json=body, headers=headers).json()["patient"]["id"]


def test_lab_result_flags_values_from_sex_specific_ranges(client, db_session, practice):
    doctor = _doctor(client, db_session, practice)
    pid = _patient(client, doctor, sex="female")
    r = client.post(f"/patients/{pid}/results", json=FBC, headers=doctor)
    assert r.status_code == 201, r.text
    res = r.json()
    by = {v["code"]: v for v in res["values"]}
    assert by["hb"]["low"] == 12.0 and by["hb"]["flag"] == "L"
    assert by["wcc"]["flag"] == ""
    assert by["plt"]["flag"] == "LL"  # below the critical limit
    assert res["finding"] == "urgent"
    assert res["reviewed_at"] is not None  # a doctor captured it
    assert res["title"] == "FBC (full blood count)"


def test_custom_range_and_unlisted_test(client, db_session, practice):
    doctor = _doctor(client, db_session, practice)
    pid = _patient(client, doctor)
    body = {"kind": "lab", "taken_on": "2026-12-10", "panel": "Other",
            "values": [{"code": "hb", "value": 12.5, "low": 13.0, "high": 17.0},
                       {"name": "Vitamin D", "value": 80, "unit": "nmol/L", "low": 75}]}
    res = client.post(f"/patients/{pid}/results", json=body, headers=doctor).json()
    assert [v["flag"] for v in res["values"]] == ["L", ""]
    assert res["finding"] == "abnormal"
    bad = {**body, "values": [{"code": "nope", "value": 1}]}
    assert client.post(f"/patients/{pid}/results", json=bad, headers=doctor).status_code == 422


def test_radiology_needs_modality_and_report(client, db_session, practice):
    doctor = _doctor(client, db_session, practice)
    pid = _patient(client, doctor)
    body = {"kind": "radiology", "taken_on": "2026-12-11", "modality": "X-ray",
            "body_region": "Knee", "laterality": "Left", "impression": "Mild osteoarthritis.",
            "finding": "abnormal",
            "data_base64": "data:application/pdf;base64," + base64.b64encode(PDF).decode()}
    r = client.post(f"/patients/{pid}/results", json=body, headers=doctor)
    assert r.status_code == 201, r.text
    assert r.json()["title"] == "X-ray knee (left)"
    assert r.json()["document_id"]
    missing = {**body, "impression": "", "report": ""}
    assert client.post(f"/patients/{pid}/results", json=missing, headers=doctor).status_code == 422


def test_reception_cannot_see_results(client, db_session, practice, reception):
    pid = _patient(client, reception)
    assert client.get(f"/patients/{pid}/results", headers=reception).status_code == 403
    assert client.post(f"/patients/{pid}/results", json=FBC, headers=reception).status_code == 403


def test_nurse_capture_goes_to_doctor_inbox(client, db_session, practice):
    doctor = _doctor(client, db_session, practice)
    make_staff(db_session, practice, "nurse@a.test", Role.nurse)
    nurse = login(client, "nurse@a.test")
    pid = _patient(client, nurse)
    res = client.post(f"/patients/{pid}/results", json=FBC, headers=nurse).json()
    assert res["reviewed_at"] is None
    assert [x["id"] for x in client.get("/results/unreviewed", headers=doctor).json()] == [res["id"]]
    assert client.post(f"/results/{res['id']}/review", headers=nurse).status_code == 403
    assert client.post(f"/results/{res['id']}/review", headers=doctor).json()["reviewed_by_name"]
    assert client.get("/results/unreviewed", headers=doctor).json() == []


def test_patient_sees_only_released_results(client, db_session, practice, monkeypatch):
    doctor = _doctor(client, db_session, practice)
    me, h = patient_token(client, practice, monkeypatch)
    body = {**FBC, "comment": "Query marrow problem", "data_base64": base64.b64encode(PDF).decode()}
    res = client.post(f"/patients/{me['id']}/results", json=body, headers=doctor).json()

    assert client.get("/portal/results", headers=h).json() == []
    assert client.get(f"/portal/results/{res['id']}/file", headers=h).status_code == 404
    # The report file is not in the patient's document list either, nor openable by id.
    assert client.get("/portal/documents", headers=h).json() == []
    assert client.get(f"/portal/documents/{res['document_id']}/file", headers=h).status_code == 404

    before = db_session.query(OutboundMessage).count()
    r = client.post(f"/results/{res['id']}/release", headers=doctor,
                    json={"patient_flag": "see_doctor", "patient_note": "Please book this week."})
    assert r.status_code == 200, r.text
    msgs = db_session.query(OutboundMessage).all()[before:]
    assert len(msgs) == 1 and "10.9" not in msgs[0].body and "ready" in msgs[0].body

    seen = client.get("/portal/results", headers=h).json()
    assert len(seen) == 1
    assert seen[0]["patient_flag_label"] == "The doctor would like to see you"
    assert "comment" not in seen[0]
    assert seen[0]["has_file"] is True
    f = client.get(f"/portal/results/{res['id']}/file", headers=h)
    assert f.status_code == 200 and f.content == PDF


def test_results_catalogue(client, db_session, practice):
    doctor = _doctor(client, db_session, practice)
    cat = client.get("/results/catalogue", headers=doctor).json()
    assert "X-ray" in cat["modalities"] and "Knee" in cat["body_regions"]
    assert any(p["name"].startswith("FBC") for p in cat["lab_panels"])
