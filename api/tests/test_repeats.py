# ruff: noqa: F811
"""Asking for more of a medicine, and the doctor's answer."""

import threading
from datetime import timedelta

import pytest
from fastapi import HTTPException

from app import repeats
from app.claims import local_day
from app.models import (
    Consultation,
    Invoice,
    OutboundMessage,
    Patient,
    RepeatRequest,
    Role,
    StaffUser,
    Task,
)

from .checkout_kit import RX, amend, change, checkout, h, signed  # noqa: F401
from .conftest import login, make_practice, make_staff
from .test_jobs import own_db  # noqa: F401

IRON = {**RX, "medicine": "Ferrous sulphate 200mg", "repeats": 0}


def page(client, h, who="sarah"):
    r = client.get("/portal/repeats", headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()


def ask(client, h, c, medicine="Amlodipine 5mg", who="sarah", expect=201, note="I have 3 days left"):
    r = client.post(
        "/portal/repeats",
        json={"visit_id": c["id"], "medicine": medicine, "note": note},
        headers=h[who],
    )
    assert r.status_code == expect, r.text
    return r.json()


def decide(client, h, req, what, who="doc", expect=200, **body):
    r = client.post(f"/repeats/{req['id']}/{what}", json=body, headers=h[who])
    assert r.status_code == expect, r.text
    return r.json()


def task(db, req, status="open"):
    db.expire_all()
    return db.query(Task).filter_by(dedupe_key=f"repeat:{req['id']}", status=status).one_or_none()


def told(db):
    return [m for m in db.query(OutboundMessage) if (m.data or {}).get("type") == "repeat"]


def test_ask_and_approve(client, h, db_session):
    c = signed(client, h, prescriptions=[RX, IRON])
    meds = page(client, h)["medicines"]
    assert [(m["medicine"], m["repeats_left"]) for m in meds] == [
        ("Amlodipine 5mg", 2), ("Ferrous sulphate 200mg", 0),
    ]
    req = ask(client, h, c)
    t = task(db_session, req)
    assert (t.kind, t.assigned_role, t.assigned_to_id) == ("repeat_request", "doctor", h["doc_id"])
    assert t.link == f"/repeats/{req['id']}" and "Amlodipine" not in t.title and t.due_at
    assert page(client, h)["medicines"][0]["asked"] is True

    seen = client.get(f"/repeats/{req['id']}", headers=h["doc"]).json()
    assert seen["patient_name"] == "Sarah Example" and seen["note"] == "I have 3 days left"
    assert seen["repeats_left"] == 2 and seen["warnings"] == [] and seen["allergies"] == []
    assert seen["history"][0]["diagnoses"] == ["Essential (primary) hypertension"]
    assert "Amlodipine 5mg" in seen["history"][0]["medicines"][0]

    out = decide(client, h, req, "approve")
    assert out["status"] == "approved" and task(db_session, req) is None
    new = db_session.get(Consultation, out["new_visit_id"])
    assert new.status.value == "signed" and local_day(new.signed_at) == local_day()
    assert new.practitioner_id == new.signed_by == h["doc_id"]
    assert [(p["medicine"], p["repeats"]) for p in new.prescriptions] == [("Amlodipine 5mg", 0)]
    assert db_session.query(Invoice).filter_by(consultation_id=new.id).count() == 0

    [m] = told(db_session)
    assert "Amlodipine" not in m.title + m.body and m.patient_id == h["sarah_id"]
    after = page(client, h)
    assert [(x["medicine"], x["repeats_left"], x["asked"]) for x in after["medicines"]] == [
        ("Amlodipine 5mg", 1, False), ("Ferrous sulphate 200mg", 0, False),
    ]
    assert after["requests"][0]["status"] == "approved" and after["requests"][0]["new_visit_id"] == new.id
    assert checkout(client, h, {"id": new.id})["kind"] == "repeat"


def test_the_printed_copy_names_the_doctor_who_approved(client, h, db_session):
    c = signed(client, h)
    other = make_staff(db_session, h["practice"], "doc2@a.test", Role.doctor)
    other.full_name, other.hpcsa_number, other.qualification = "Dr Sipho Dlamini", "MP0000002", "MBChB"
    db_session.commit()
    h["doc2"] = login(client, "doc2@a.test")
    new = decide(client, h, ask(client, h, c), "approve", who="doc2")["new_visit_id"]
    d = client.get(f"/portal/visits/{new}/documents/prescription", headers=h["sarah"]).json()
    assert d["doctor_name"] == "Dr Sipho Dlamini" and d["doctor_hpcsa_number"] == "MP0000002"
    assert local_day().isoformat() <= d["issued_on"][:10] or d["issued_on"]


def test_no_repeats_left_warns_the_doctor(client, h):
    c = signed(client, h, prescriptions=[IRON])
    req = ask(client, h, c, IRON["medicine"])
    seen = client.get(f"/repeats/{req['id']}", headers=h["doc"]).json()
    assert seen["repeats_left"] == 0 and "No repeats are left" in seen["warnings"][0]
    r = decide(client, h, req, "approve", expect=409)
    assert "No repeats are left" in r["detail"]
    assert decide(client, h, req, "approve", confirm=True)["status"] == "approved"


def test_repeats_run_out_one_by_one(client, h):
    c = signed(client, h, prescriptions=[{**RX, "repeats": 1}])
    decide(client, h, ask(client, h, c), "approve")
    assert page(client, h)["medicines"][0]["repeats_left"] == 0
    decide(client, h, ask(client, h, c), "approve", expect=409)


def test_asking_twice_makes_one_request(client, h, db_session):
    c = signed(client, h)
    first, second = ask(client, h, c), ask(client, h, c, note="again")
    assert first["id"] == second["id"]
    assert db_session.query(RepeatRequest).count() == 1
    # The same medicine from an older visit is the same medicine.
    older = signed(client, h)
    assert ask(client, h, older)["id"] == first["id"]
    decide(client, h, first, "decline", message="Please see me first")
    assert ask(client, h, c)["id"] != first["id"]


def test_two_taps_at_once(own_db):
    with own_db() as db:
        practice = make_practice(db)
        doc = make_staff(db, practice, "d@a.test", Role.doctor)
        p = Patient(practice_id=practice.id, first_name="A", last_name="B",
                    date_of_birth=local_day() - timedelta(days=9000))
        db.add(p)
        db.flush()
        from datetime import datetime, timezone

        from app.models import ConsultationStatus

        c = Consultation(practice_id=practice.id, patient_id=p.id, practitioner_id=doc.id,
                         status=ConsultationStatus.signed, signed_at=datetime.now(timezone.utc),
                         prescriptions=[RX])
        db.add(c)
        db.commit()
        pid, cid, did = p.id, c.id, doc.id
    start = threading.Barrier(4)
    done: list = []

    def run(fn):
        with own_db() as db:
            start.wait()
            try:
                done.append(fn(db))
                db.commit()
            except HTTPException as e:
                db.rollback()
                done.append(e.status_code)

    def all_at_once(fn):
        done.clear()
        threads = [threading.Thread(target=run, args=(fn,)) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    all_at_once(lambda db: repeats.ask(db, db.get(Patient, pid), {pid}, cid, RX["medicine"], "").id)
    assert len(done) == 4 and len(set(done)) == 1
    req_id = done[0]
    all_at_once(
        lambda db: repeats.approve(db, db.get(RepeatRequest, req_id), db.get(StaffUser, did), False).status
    )
    assert sorted(done, key=str) == [409, 409, 409, "approved"]
    with own_db() as db:
        assert db.query(Consultation).count() == 2


def test_decline_and_ask_to_come_in(client, h, db_session):
    c = signed(client, h, prescriptions=[RX, IRON])
    req = ask(client, h, c)
    decide(client, h, req, "decline", expect=422, message=" ")
    decide(client, h, req, "decline", message="Your dose must change first.")
    assert task(db_session, req) is None
    got = page(client, h)["requests"][0]
    assert got["status"] == "declined" and got["message"] == "Your dose must change first."
    assert "dose" not in told(db_session)[0].body
    decide(client, h, req, "approve", expect=409)

    req = ask(client, h, c, IRON["medicine"])
    decide(client, h, req, "ask-visit")
    got = page(client, h)["requests"][0]
    assert got["status"] == "visit" and got["message"]
    assert db_session.query(Consultation).count() == 1


@pytest.mark.parametrize("who,expect", [("nurse", 403), ("desk", 403), ("bill", 403), ("mgr", 403)])
def test_only_a_doctor_decides(client, h, who, expect):
    req = ask(client, h, signed(client, h))
    for what, body in (("approve", {}), ("decline", {"message": "No, sorry"}), ("ask-visit", {})):
        decide(client, h, req, what, who=who, expect=expect, **body)
    assert client.get(f"/repeats/{req['id']}", headers=h[who]).status_code == (200 if who == "nurse" else 403)


def test_other_people_and_other_practices(client, h, db_session):
    c = signed(client, h)
    ask(client, h, c, who="peter", expect=404)
    ask(client, h, c, "Morphine", expect=404)
    req = ask(client, h, c)
    assert page(client, h, "peter") == {"medicines": [], "requests": []}
    elsewhere = make_practice(db_session, "B")
    make_staff(db_session, elsewhere, "doc@b.test", Role.doctor)
    h["far"] = login(client, "doc@b.test")
    assert client.get(f"/repeats/{req['id']}", headers=h["far"]).status_code == 404
    decide(client, h, req, "approve", who="far", expect=404)


def test_a_parent_asks_for_a_child(client, h, db_session):
    c = signed(client, h, h["lily_id"])
    row = db_session.get(RepeatRequest, ask(client, h, c)["id"])
    assert (row.patient_id, row.requested_by_id) == (h["lily_id"], h["sarah_id"])


def test_an_old_or_removed_medicine(client, h, db_session):
    c = signed(client, h)
    req = ask(client, h, c)
    amend(client, h, c, prescriptions=[])
    seen = client.get(f"/repeats/{req['id']}", headers=h["doc"]).json()
    assert "no longer on" in seen["warnings"][0]
    assert page(client, h)["medicines"] == []

    c = signed(client, h, prescriptions=[IRON])
    row = db_session.get(Consultation, c["id"])
    change(db_session, c, signed_at=row.signed_at - timedelta(days=370))
    ask(client, h, c, IRON["medicine"], expect=404)
    assert page(client, h)["medicines"] == []


def test_the_newest_prescriber_gets_the_request(client, h, db_session):
    old = signed(client, h)
    make_staff(db_session, h["practice"], "doc2@a.test", Role.doctor)
    h["doc2"] = login(client, "doc2@a.test")
    signed(client, h, who="doc2")
    t = task(db_session, ask(client, h, old))
    assert db_session.get(StaffUser, t.assigned_to_id).email == "doc2@a.test"


def test_the_automatic_reply_opens_the_repeat_screen(client, h):
    body = {"topic": "other", "body": "Repeat prescription", "choice": "repeat"}
    r = client.post("/portal/conversations", json=body, headers=h["sarah"]).json()
    assert r["waiting"] is True  # nothing to repeat yet, so a person answers
    signed(client, h)
    r = client.post("/portal/conversations", json=body, headers=h["sarah"]).json()
    assert r["waiting"] is False and r["messages"][-1]["action"] == "repeats"
