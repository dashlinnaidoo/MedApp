"""Notes save themselves while the doctor types. An older screen must never overwrite newer notes."""

import threading
from datetime import date, datetime, timedelta, timezone

import pytest

from app.db import get_db
from app.main import app
from app.models import (
    Appointment,
    AuditLog,
    BookingSource,
    Consultation,
    ConsultationVersion,
    Patient,
    Practice,
    Role,
)
from app.services import new_reference

from .conftest import login, make_practice, make_staff
from .test_clinical_billing import booked_patient, setup_team
from .test_jobs import own_db  # noqa: F401  (a fixture)


@pytest.fixture()
def team(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    _, appt = booked_patient(client, h)
    h["c"] = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["doc"]).json()
    return h


def save(client, h, base, who="doc", autosave=True, **fields):
    return client.patch(f"/consultations/{h['c']['id']}", headers=h[who],
                        json={"autosave": autosave, "base_version": base, **fields})


def stored(db, h) -> Consultation:
    db.expire_all()
    return db.get(Consultation, h["c"]["id"])


def rows(db, h):
    return db.query(ConsultationVersion).filter_by(consultation_id=h["c"]["id"]).order_by(
        ConsultationVersion.id).all()


def test_an_old_screen_cannot_overwrite_newer_notes(client, db_session, team):
    v = team["c"]["version"]
    first = save(client, team, v, notes="Typed on the computer")
    assert first.status_code == 200 and first.json()["version"] == v + 1
    for autosave in (True, False):
        stale = save(client, team, v, autosave=autosave, notes="Typed on the tablet")
        assert stale.status_code == 409 and "another screen" in stale.json()["detail"]
    c = stored(db_session, team)
    assert (c.notes, c.version) == ("Typed on the computer", v + 1)
    assert save(client, team, v + 1, notes="Both together").status_code == 200


def test_autosave_must_say_what_it_started_from(client, team):
    assert save(client, team, None, notes="x").status_code == 422


def test_signed_notes_never_save_themselves(client, db_session, team):
    v = save(client, team, 1, notes="Final", bill_to="private").json()["version"]
    assert client.post(f"/consultations/{team['c']['id']}/sign", headers=team["doc"]).status_code == 200
    v = stored(db_session, team).version
    r = save(client, team, v, notes="Late typing", amendment_reason="x")
    assert r.status_code == 409 and "signed" in r.json()["detail"]
    assert stored(db_session, team).notes == "Final"


def test_signing_needs_the_newest_notes(client, db_session, team):
    save(client, team, 1, notes="Newer", bill_to="private")
    url = f"/consultations/{team['c']['id']}/sign"
    r = client.post(url, json={"base_version": 1}, headers=team["doc"])
    assert r.status_code == 409 and "another screen" in r.json()["detail"]
    assert stored(db_session, team).status.value == "draft"
    assert client.post(url, json={"base_version": 2}, headers=team["doc"]).status_code == 200


def test_a_nurse_saves_only_vitals_and_symptoms(client, db_session, team):
    assert save(client, team, 1, "nurse", notes="x").status_code == 403
    r = save(client, team, 1, "nurse", vitals={"pulse": 70}, symptoms="Cough")
    assert r.status_code == 200
    # The doctor's screen has to catch up first.
    assert save(client, team, 1, notes="Doctor typing").status_code == 409
    assert save(client, team, 2, notes="Doctor typing").status_code == 200
    c = stored(db_session, team)
    assert (c.vitals["pulse"], c.symptoms, c.notes) == (70, "Cough", "Doctor typing")
    assert save(client, team, 3, "desk", symptoms="x").status_code == 403


def test_typing_for_an_hour_keeps_a_few_versions(client, db_session, team):
    v = 1
    for i in range(30):
        v = save(client, team, v, notes="a" * i).json()["version"]
    assert v == 31 and len(rows(db_session, team)) == 1
    rows(db_session, team)[0].edited_at = datetime.now(timezone.utc) - timedelta(minutes=11)
    db_session.commit()
    v = save(client, team, v, notes="ten minutes later").json()["version"]
    assert [r.version for r in rows(db_session, team)] == [1, v]
    # Pressing Save always keeps a version, and every change is in the audit log.
    v = save(client, team, v, autosave=False, notes="saved by hand").json()["version"]
    assert rows(db_session, team)[-1].snapshot["notes"] == "saved by hand"
    assert db_session.query(AuditLog).filter_by(entity="consultation", action="autosave").count() == 31
    # Nothing to save changes nothing.
    assert save(client, team, v).json()["version"] == v


def test_one_persons_unsaved_version_is_kept_before_the_next_person_types(client, db_session, team):
    save(client, team, 1, notes="Doctor one's words")
    make_staff(db_session, db_session.query(Practice).first(), "doc2@a.test", Role.doctor)
    team["doc2"] = login(client, "doc2@a.test")
    save(client, team, 2, "doc2", notes="Doctor two's words")
    kept = rows(db_session, team)[-1]
    assert kept.snapshot["notes"] == "Doctor one's words" and kept.edited_by == team["c"]["practitioner_id"]


def test_what_was_signed_can_be_read_after_an_amendment(client, db_session, team):
    save(client, team, 1, notes="As signed", bill_to="private")
    client.post(f"/consultations/{team['c']['id']}/sign", headers=team["doc"])
    r = client.patch(f"/consultations/{team['c']['id']}", headers=team["doc"],
                     json={"notes": "Changed", "amendment_reason": "Typo", "base_version": 2})
    assert r.status_code == 200, r.text
    assert [x.snapshot["notes"] for x in rows(db_session, team)][-2:] == ["As signed", "Changed"]


def test_another_practice_cannot_save(client, db_session, team):
    make_staff(db_session, make_practice(db_session, "B"), "doc@b.test", Role.doctor)
    team["other"] = login(client, "doc@b.test")
    assert save(client, team, 1, "other", notes="x").status_code == 404


# --- real connections side by side ------------------------------------------------


@pytest.fixture()
def busy(own_db, client):  # noqa: F811
    def session():
        db = own_db()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = session
    with own_db() as db:
        practice = make_practice(db)
        h = setup_team(client, db, practice)
        p = Patient(practice_id=practice.id, first_name="A", last_name="B", date_of_birth=date(1990, 1, 1))
        db.add(p)
        db.flush()
        a = Appointment(practice_id=practice.id, patient_id=p.id, starts_at=datetime.now(timezone.utc),
                        reference=new_reference(), source=BookingSource.reception)
        db.add(a)
        db.commit()
        h["appt"], h["db"] = a.id, own_db
    return h


def at_once(*calls):
    start, out = threading.Barrier(len(calls)), [None] * len(calls)

    def go(i, call):
        start.wait()
        out[i] = call()

    threads = [threading.Thread(target=go, args=x) for x in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


def test_two_people_opening_a_visit_share_one_record(client, busy):
    def opened(who):
        return lambda: client.post("/consultations", json={"appointment_id": busy["appt"]}, headers=busy[who])
    ids = {r.json()["id"] for r in at_once(opened("doc"), opened("nurse"), opened("doc"), opened("nurse"))}
    assert len(ids) == 1
    with busy["db"]() as db:
        assert db.query(Consultation).count() == 1


def test_two_saves_at_the_same_moment(client, busy):
    busy["c"] = client.post("/consultations", json={"appointment_id": busy["appt"]},
                            headers=busy["doc"]).json()
    got = at_once(*(lambda i=i: save(client, busy, 1, notes=f"Screen {i}") for i in range(4)))
    assert sorted(r.status_code for r in got) == [200, 409, 409, 409]
    winner = next(r.json()["notes"] for r in got if r.status_code == 200)
    with busy["db"]() as db:
        assert stored(db, busy).notes == winner


def test_saving_while_somebody_signs(client, busy):
    busy["c"] = client.post("/consultations", json={"appointment_id": busy["appt"]},
                            headers=busy["doc"]).json()
    v = save(client, busy, 1, notes="Before", bill_to="private").json()["version"]
    signed, saved = at_once(
        lambda: client.post(f"/consultations/{busy['c']['id']}/sign", json={"base_version": v},
                            headers=busy["doc"]),
        lambda: save(client, busy, v, notes="At the last moment"))
    # One of them wins. Notes never change under a signature.
    assert sorted((signed.status_code, saved.status_code)) == [200, 409]
    with busy["db"]() as db:
        c = stored(db, busy)
        assert (c.status.value, c.notes) in (("signed", "Before"), ("draft", "At the last moment"))
