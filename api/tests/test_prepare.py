# ruff: noqa: F811
"""Getting ready for a visit: the practice's forms, the link, and the same steps in the app."""

import re
from datetime import datetime, timedelta, timezone

import pytest

from app.models import (
    Appointment,
    AppointmentStatus,
    AuditLog,
    FormResponse,
    OutboundMessage,
    Patient,
    PracticeForm,
    Tariff,
    VisitPrep,
    VisitType,
)

from .conftest import make_practice, patient_token
from .test_booking import DAY, at, book, morning, move, team, told  # noqa: F401
from .test_documents import JPEG, b64

QUESTIONS = [
    {"label": "Do you smoke?", "type": "yes_no", "required": True},
    {"label": "How did you hear about us?", "type": "choice", "options": ["Friend", "Internet"]},
    {"label": "Last tetanus injection", "type": "date"},
    {"label": "Anything else?", "type": "long_text"},
]
BORN = "1990-04-12"


def add_form(client, h, title="Health questions", **kw):
    r = client.post("/practice-forms", headers=h["mgr"], json={"title": title, "questions": QUESTIONS, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def token_of(db, patient_id):
    """The link in the last message, as the patient would tap it."""
    rows = (
        db.query(OutboundMessage).filter_by(patient_id=patient_id).order_by(OutboundMessage.created_at.desc())
    )
    return next(m.group(1) for r in rows if (m := re.search(r"/prepare/([\w-]+)", r.body)))


def open_link(client, token, born=BORN):
    return client.post(f"/prepare/{token}/open", json={"date_of_birth": born})


@pytest.fixture()
def linked(client, db_session, team):
    """Sarah's visit, opened from the link in her message."""
    db_session.query(Tariff).one().amount_cents = 45000
    db_session.add(
        VisitType(practice_id=team["practice_id"], name="Check-up", minutes=15, tariff_code="0190")
    )
    db_session.commit()
    form = add_form(client, team)
    appt = book(client, team, at(8), "Check-up").json()
    token = token_of(db_session, team["sarah_id"])
    r = open_link(client, token)
    assert r.status_code == 200, r.text
    return {
        "appt": appt,
        "token": token,
        "form": form,
        "base": f"/prepare/{token}/prep",
        "h": {"Authorization": f"Bearer {r.json()['access_token']}"},
    }


def answers(form, *values):
    return {q["id"]: v for q, v in zip(form["questions"], values, strict=False)}


# --- the practice's forms ----------------------------------------------------


def test_the_manager_makes_forms(client, db_session, team):
    assert (
        client.post(
            "/practice-forms", headers=team["desk"], json={"title": "X", "questions": QUESTIONS}
        ).status_code
        == 403
    )
    f = add_form(client, team)
    assert f["version"] == 1 and len({q["id"] for q in f["questions"]}) == 4
    same = client.patch(f"/practice-forms/{f['id']}", headers=team["mgr"], json={"active": True}).json()
    assert same["version"] == 1
    f["questions"][0]["label"] = "Do you smoke or vape?"
    new = client.patch(
        f"/practice-forms/{f['id']}", headers=team["mgr"], json={"questions": f["questions"]}
    ).json()
    assert new["version"] == 2 and new["questions"][0]["id"] == f["questions"][0]["id"]
    for bad, why in [
        ({"questions": []}, "question"),
        ({"questions": [{"label": "Pick", "type": "choice"}]}, "choices"),
        ({"title": "  ", "questions": QUESTIONS}, "Title"),
    ]:
        r = client.post("/practice-forms", headers=team["mgr"], json={"title": "T", **bad})
        assert r.status_code == 422 and why in r.json()["detail"], r.text
    other = PracticeForm(practice_id=make_practice(db_session, "B").id, title="Theirs")
    db_session.add(other)
    db_session.commit()
    assert (
        client.patch(f"/practice-forms/{other.id}", headers=team["mgr"], json={"active": False}).status_code
        == 404
    )
    assert len(client.get("/practice-forms", headers=team["mgr"]).json()) == 1


# --- the link ------------------------------------------------------------------


def test_the_link_asks_for_the_date_of_birth_and_gives_nothing_away(client, linked, team):
    r = client.get(f"/prepare/{linked['token']}")
    assert r.status_code == 200 and set(r.json()) == {"practice_name", "practice_phone"}
    assert client.get(linked["base"]).status_code == 401
    assert client.get(linked["base"], headers=team["sarah"]).status_code == 401
    seen = client.get(linked["base"], headers=linked["h"]).json()
    assert seen["patient_name"] == "Sarah Example" and seen["forms"][0]["done"] is False
    # It opens this visit's steps and nothing else.
    for path in ("/portal/me", "/auth/me", "/appointments/queue"):
        assert client.get(path, headers=linked["h"]).status_code == 401
    from starlette.websockets import WebSocketDisconnect

    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(f"/ws/queue?token={linked['h']['Authorization'][7:]}"),
    ):
        pass


def test_five_wrong_dates_of_birth_block_the_link(client, db_session, linked, team):
    t = linked["token"]
    assert "4 tries left" in open_link(client, t, "1990-04-13").json()["detail"]
    for _ in range(4):
        assert open_link(client, t, "1980-01-01").status_code in (403, 429)
    r = open_link(client, t)  # the right one is too late now
    assert r.status_code == 429 and "new link" in r.json()["detail"]
    # Someone who is already in is out again too, and a new link starts over.
    assert client.get(linked["base"], headers=linked["h"]).status_code == 401
    r = client.post(f"/appointments/{linked['appt']['id']}/prep-link", headers=team["desk"])
    assert r.status_code == 200, r.text
    new = token_of(db_session, team["sarah_id"])
    assert new != t and open_link(client, new).status_code == 200
    assert client.get(f"/prepare/{t}").status_code == 404


def test_only_a_hash_of_the_link_is_kept(db_session, linked):
    prep = db_session.query(VisitPrep).one()
    assert linked["token"] not in (prep.token_hash or "") and len(linked["token"]) >= 43


@pytest.mark.parametrize("what", ["yesterday", "cancelled", "completed"])
def test_the_link_stops_after_the_visit(client, db_session, linked, what):
    a = db_session.get(Appointment, linked["appt"]["id"])
    if what == "yesterday":
        a.starts_at = datetime.now(timezone.utc) - timedelta(days=1)
    else:
        a.status = AppointmentStatus(what)
    db_session.commit()
    for r in (
        client.get(f"/prepare/{linked['token']}"),
        open_link(client, linked["token"]),
        client.get(linked["base"], headers=linked["h"]),
    ):
        assert r.status_code == 410 and "phone the practice" in r.json()["detail"].lower()


def test_a_guessed_link_is_not_found(client):
    assert client.get("/prepare/" + "x" * 43).status_code == 404
    assert open_link(client, "x" * 43).status_code == 404


def test_the_link_keeps_working_when_the_visit_moves(client, db_session, linked, team):
    assert move(client, team, linked["appt"], at(8, 30)).status_code == 200
    client.post(f"{linked['base']}/consent", json={"signed_name": "Sarah Example"}, headers=linked["h"])
    r = client.post(
        "/appointments",
        headers=team["desk"],
        json={
            "patient_id": team["sarah_id"],
            "starts_at": at(8, 45).isoformat(),
            "practitioner_id": team["doc_id"],
            "consultation_type": "Check-up",
            "replaces_id": linked["appt"]["id"],
        },
    )
    assert r.status_code == 201
    seen = client.get(f"/portal/appointments/{r.json()['id']}/prep", headers=team["sarah"]).json()
    assert seen["consent_at"] is not None
    assert open_link(client, linked["token"]).status_code == 200
    assert db_session.query(VisitPrep).count() == 1


def test_who_gets_a_link(client, db_session, team):
    def booked(source, **kw):
        pid = client.post(
            "/patients",
            headers=team["desk"],
            json={"first_name": "T", "last_name": "N", "date_of_birth": "1985-01-01", **kw},
        ).json()["patient"]["id"]
        a = client.post(
            "/appointments",
            headers=team["desk"],
            json={"patient_id": pid, "starts_at": at(8).isoformat(), "source": source},
        ).json()
        body = db_session.query(OutboundMessage).filter_by(patient_id=pid).one().body
        return a, "/prepare/" in body

    a, sent = booked("phone_call", mobile_number="0820000021")
    assert sent
    r = client.post(f"/appointments/{a['id']}/prep-link", headers=team["desk"])
    assert r.status_code == 409 and "just sent" in r.json()["detail"]
    a, sent = booked("reception", mobile_number="0820000022")
    assert not sent
    assert client.post(f"/appointments/{a['id']}/prep-link", headers=team["bill"]).status_code == 403
    assert (
        "/prepare/" in client.post(f"/appointments/{a['id']}/prep-link", headers=team["desk"]).json()["url"]
    )
    a, sent = booked("phone_call", contact_channel="in_person")
    assert not sent
    r = client.post(f"/appointments/{a['id']}/prep-link", headers=team["desk"])
    assert r.status_code == 409 and "with them" in r.json()["detail"]


# --- the steps -----------------------------------------------------------------


def test_all_the_steps(client, db_session, linked, told, team):
    h, base, form = linked["h"], linked["base"], linked["form"]
    r = client.post(
        f"{base}/details",
        headers=h,
        json={
            "email": "sarah@example.com",
            "address": "1 Main Road",
            "proxy_name": "Ben",
            "proxy_mobile": "082 111 1111",
            "medical_aid_scheme": "Demo",
            "medical_aid_number": "M1",
            "dependant_code": "00",
            "mobile_number": "0829999999",
            "allergies": ["None"],
        },
    )
    assert r.status_code == 200, r.text
    p = db_session.get(Patient, team["sarah_id"])
    assert (p.email, p.proxy_mobile, p.medical_aid_number) == ("sarah@example.com", "+27821111111", "M1")
    # The number is how they sign in, so a link can't change it.
    assert p.mobile_number == "+27820000001"
    assert r.json()["details_confirmed_at"]

    r = client.post(
        f"{base}/forms/{form['id']}", headers=h, json={"answers": {}, "signed_name": "Sarah Example"}
    )
    assert r.status_code == 422 and "Do you smoke?" in r.json()["detail"]
    r = client.post(
        f"{base}/forms/{form['id']}",
        headers=h,
        json={"answers": answers(form, "yes", "Friend", "2020-02-30"), "signed_name": "Sarah Example"},
    )
    assert r.status_code == 422 and "date" in r.json()["detail"]
    r = client.post(
        f"{base}/forms/{form['id']}",
        headers=h,
        json={"answers": answers(form, "maybe"), "signed_name": "Sarah Example"},
    )
    assert r.status_code == 422
    good = {
        "answers": answers(form, "no", "Internet", "2020-02-03", " Hello "),
        "signed_name": "Sarah Example",
    }
    for _ in range(2):  # a second tap
        r = client.post(f"{base}/forms/{form['id']}", headers=h, json=good)
        assert r.status_code == 200, r.text
    assert r.json()["forms"][0]["done"] is True
    saved = db_session.query(FormResponse).one()
    assert saved.answers == answers(form, "no", "Internet", "2020-02-03", "Hello")
    assert db_session.query(VisitPrep).one().forms_completed_at is not None

    r = client.post(f"{base}/consent", headers=h, json={"signed_name": "Sarah Example"})
    assert r.json()["consent_at"]
    r = client.post(f"{base}/cost", headers=h, json={"fee_cents": 1})
    assert r.status_code == 409 and "changed" in r.json()["detail"]
    r = client.post(f"{base}/cost", headers=h, json={"fee_cents": 45000})
    assert r.json()["cost_accepted_at"] and r.json()["all_done"] is True
    shown = db_session.query(VisitPrep).one().cost_shown
    assert shown["fee_cents"] == 45000 and shown["patient_cents"] is None and shown["basis"] == "not_checked"
    assert told.count("appointment.changed") >= 5
    said = [
        a["what"]
        for a in client.get(f"/appointments/{linked['appt']['id']}/activity", headers=team["desk"]).json()
    ]
    assert said == [
        "Booked",
        "Details confirmed",
        "Form filled in",
        "Agreed to the privacy notice",
        "Agreed to the cost",
    ]


def test_a_changed_medical_aid_must_be_checked_again(client, db_session, linked, team):
    p = db_session.get(Patient, team["sarah_id"])
    p.medical_aid_scheme, p.medical_aid_number = "Demo", "M1"
    p.medical_aid_verified_at = datetime.now(timezone.utc)
    db_session.commit()
    client.post(f"{linked['base']}/details", headers=linked["h"], json={"medical_aid_number": "M1"})
    assert db_session.get(Patient, p.id).medical_aid_verified_at is not None
    client.post(f"{linked['base']}/details", headers=linked["h"], json={"medical_aid_number": "M2"})
    assert db_session.get(Patient, p.id).medical_aid_verified_at is None


def test_a_card_photo_goes_in_the_file_of_the_patient_being_seen(client, linked, team, monkeypatch):
    monkeypatch.setattr("app.documents.read_card_details", lambda doc: (None, "Card saved."))
    r = client.post(
        f"{linked['base']}/medical-aid-card", headers=linked["h"], json={"data_base64": b64(JPEG)}
    )
    assert r.status_code == 201, r.text
    assert r.json()["document"]["patient_id"] == team["sarah_id"]


def test_old_answers_keep_the_questions_they_answered(client, db_session, linked, team):
    f, h = linked["form"], linked["h"]
    client.post(
        f"{linked['base']}/forms/{f['id']}",
        headers=h,
        json={"answers": answers(f, "yes"), "signed_name": "Sarah Example"},
    )
    changed = [{**f["questions"][0], "label": "Do you drink?"}, *f["questions"][1:]]
    client.patch(
        f"/practice-forms/{f['id']}", headers=team["mgr"], json={"title": "New", "questions": changed}
    )
    # They aren't asked again for this visit.
    assert client.get(linked["base"], headers=h).json()["forms"][0]["done"] is True
    (r,) = client.get(f"/patients/{team['sarah_id']}/form-responses", headers=team["doc"]).json()
    assert (r["title"], r["version"], r["signed_name"]) == ("Health questions", 1, "Sarah Example")
    assert r["answers"][0] == {"question": "Do you smoke?", "answer": "Yes"}
    # Answers are about health, so the front desk doesn't read them.
    for who in ("desk", "bill", "mgr"):
        assert (
            client.get(f"/patients/{team['sarah_id']}/form-responses", headers=team[who]).status_code == 403
        )
    theirs = Patient(
        practice_id=make_practice(db_session, "B").id, first_name="X", last_name="Y", date_of_birth=DAY
    )
    db_session.add(theirs)
    db_session.commit()
    assert client.get(f"/patients/{theirs.id}/form-responses", headers=team["doc"]).status_code == 404


def test_answers_are_kept_for_the_next_visit_until_the_form_changes(client, db_session, linked, team):
    f = linked["form"]
    client.post(
        f"{linked['base']}/forms/{f['id']}",
        headers=linked["h"],
        json={"answers": answers(f, "yes"), "signed_name": "Sarah Example"},
    )
    nxt = book(client, team, at(8, 30)).json()
    path = f"/portal/appointments/{nxt['id']}/prep"
    assert client.get(path, headers=team["sarah"]).json()["forms"][0]["done"] is True
    client.patch(f"/practice-forms/{f['id']}", headers=team["mgr"], json={"intro": "Please read."})
    assert client.get(path, headers=team["sarah"]).json()["forms"][0]["done"] is False


def test_a_form_for_new_patients_only(client, db_session, linked, team):
    add_form(client, team, "Welcome", applies_to="new")
    titles = lambda: [f["title"] for f in client.get(linked["base"], headers=linked["h"]).json()["forms"]]  # noqa: E731
    assert titles() == ["Health questions", "Welcome"]
    db_session.add(
        Appointment(
            practice_id=team["practice_id"],
            patient_id=team["sarah_id"],
            reference="AAAAAA",
            starts_at=datetime.now(timezone.utc) - timedelta(days=30),
            source="reception",
            status=AppointmentStatus.completed,
        )
    )
    db_session.commit()
    assert titles() == ["Health questions"]


def test_a_parent_does_it_for_a_child_in_the_app(client, db_session, practice, team, monkeypatch):
    lily = Patient(
        practice_id=practice.id,
        first_name="Lily",
        last_name="Example",
        guardian_patient_id=team["sarah_id"],
        date_of_birth=datetime(2018, 2, 3).date(),
    )
    db_session.add(lily)
    db_session.commit()
    form = add_form(client, team)
    appt = book(client, team, at(8), for_patient_id=lily.id).json()
    base = f"/portal/appointments/{appt['id']}/prep"
    seen = client.get(base, headers=team["sarah"]).json()
    assert seen["patient_name"] == "Lily Example" and seen["for_child"] is True
    r = client.post(
        f"{base}/forms/{form['id']}",
        headers=team["sarah"],
        json={"answers": answers(form, "no"), "signed_name": "Sarah Example"},
    )
    assert r.status_code == 200
    client.post(f"{base}/consent", headers=team["sarah"], json={"signed_name": "Sarah Example"})
    client.post(f"{base}/details", headers=team["sarah"], json={"address": "1 Main Road"})
    db_session.refresh(lily)
    assert lily.popia_consent_at and lily.address == "1 Main Road"
    assert db_session.get(Patient, team["sarah_id"]).address is None
    a = db_session.query(AuditLog).filter_by(entity_id=appt["id"], action="prep_consent").one()
    assert a.actor == f"patient:{team['sarah_id']}" and a.detail["signed_name"] == "Sarah Example"
    # Lily has no phone: the link went to her mother, and asks for Lily's date of birth.
    t = token_of(db_session, lily.id)
    assert open_link(client, t).status_code == 403 and open_link(client, t, "2018-02-03").status_code == 200
    _, thabo = patient_token(client, practice, monkeypatch, mobile="0820000002", first_name="Thabo")
    assert client.get(base, headers=thabo).status_code == 404


def test_reception_does_it_with_a_patient_who_has_no_phone(client, db_session, linked, team):
    base, f = f"/appointments/{linked['appt']['id']}/prep", linked["form"]
    seen = client.get(base, headers=team["desk"]).json()
    assert seen["forms"][0]["done"] is False
    assert client.post(f"{base}/details", headers=team["desk"], json={}).status_code == 200
    # The front desk doesn't type health answers: the paper form goes to the nurse or doctor.
    r = client.post(f"{base}/forms/{f['id']}/paper", headers=team["desk"])
    assert r.json()["forms"][0]["done"] is True
    assert (
        client.post(
            f"{base}/forms/{f['id']}",
            headers=team["desk"],
            json={"answers": answers(f, "no"), "signed_name": "S"},
        ).status_code
        == 404
    )
    (r,) = client.get(f"/patients/{team['sarah_id']}/form-responses", headers=team["doc"]).json()
    assert r["on_paper"] is True and r["answers"] == []
    assert client.post(f"{base}/cost", headers=team["desk"], json={"fee_cents": 45000}).status_code == 200
    assert client.get(base, headers=team["bill"]).status_code == 403
    other = make_practice(db_session, "B")
    p = Patient(practice_id=other.id, first_name="X", last_name="Y", date_of_birth=DAY)
    db_session.add(p)
    db_session.flush()
    a = Appointment(
        practice_id=other.id, patient_id=p.id, starts_at=at(8), reference="BBBBBB", source="reception"
    )
    db_session.add(a)
    db_session.commit()
    assert client.get(f"/appointments/{a.id}/prep", headers=team["desk"]).status_code == 404
    assert client.post(f"/appointments/{a.id}/prep-link", headers=team["desk"]).status_code == 404
