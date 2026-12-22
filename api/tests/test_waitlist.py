# ruff: noqa: F811
"""The waiting list: an opened time goes to the first person it suits."""

import threading
from datetime import datetime, time, timedelta, timezone

import pytest
from sqlalchemy.orm import sessionmaker

from app import jobs, waitlist
from app.models import (
    Appointment,
    BookingSource,
    OutboundMessage,
    Patient,
    Practice,
    PractitionerSchedule,
    Role,
    StaffUser,
    VisitType,
    WaitlistEntry,
    WaitlistOffer,
)

from .conftest import make_practice, patient_token
from .test_booking import DAY, at, book, clock, free, morning, team, told  # noqa: F401
from .test_jobs import own_db  # noqa: F401


def person(db, h, first, **kw):
    p = Patient(
        practice_id=h["practice_id"],
        first_name=first,
        last_name="W",
        date_of_birth=DAY.replace(year=1980, day=1),
        mobile_number=kw.pop("mobile", None),
        **kw,
    )
    db.add(p)
    db.commit()
    return p


def waits(db, h, patient, **kw):
    e = WaitlistEntry(
        **{
            "practice_id": h["practice_id"],
            "patient_id": patient.id,
            "practitioner_id": h["doc_id"],
            "from_day": DAY,
            "to_day": DAY,
            **kw,
        }
    )
    db.add(e)
    db.commit()
    return e


def opened(db, h, starts=None, minutes=15, **kw):
    o = waitlist.offer_slot(db, h["doc_id"], starts or at(8), minutes, **kw)
    db.commit()
    return o


def status(db, row):
    db.expire_all()
    return db.get(type(row), row.id).status


def test_the_first_in_line_is_offered_the_time(db_session, team):
    a, b = person(db_session, team, "A", mobile="+27820000011"), person(db_session, team, "B")
    late = waits(db_session, team, b, created_at=datetime.now(timezone.utc))
    first = waits(db_session, team, a, created_at=datetime.now(timezone.utc) - timedelta(hours=1))
    o = opened(db_session, team)
    assert o.entry_id == first.id and status(db_session, first) == "offered"
    left = o.expires_at - datetime.now(timezone.utc)
    assert timedelta(minutes=29) < left <= timedelta(minutes=30)
    m = db_session.query(OutboundMessage).filter_by(patient_id=a.id).one()
    assert m.title == "A time has opened" and m.data["type"] == "waitlist"
    # One open offer for each time.
    assert opened(db_session, team) is None
    assert status(db_session, late) == "waiting"


@pytest.mark.parametrize(
    "wish",
    [
        {"from_day": DAY + timedelta(days=1), "to_day": DAY + timedelta(days=2)},
        {"from_day": DAY - timedelta(days=3), "to_day": DAY - timedelta(days=1)},
        {"part_of_day": "afternoon"},
        {"visit_type": "Procedure"},  # 30 minutes doesn't fit in 15
        {"status": "cancelled"},
        {"status": "booked"},
    ],
)
def test_only_people_the_time_suits(db_session, team, wish):
    waits(db_session, team, person(db_session, team, "A"), **wish)
    assert opened(db_session, team) is None


def test_any_doctor_and_the_right_part_of_the_day(db_session, team):
    e = waits(
        db_session,
        team,
        person(db_session, team, "A"),
        practitioner_id=None,
        part_of_day="morning",
        visit_type="Procedure",
    )
    o = opened(db_session, team, minutes=30)
    assert (o.entry_id, o.duration_minutes) == (e.id, 30)


def test_not_when_already_booked_then_or_for_another_practice_or_doctor(client, db_session, team):
    sarah = db_session.get(Patient, team["sarah_id"])
    waits(db_session, team, sarah)
    db_session.add(
        Appointment(
            practice_id=team["practice_id"],
            patient_id=sarah.id,
            starts_at=at(8),
            reference="AAAAAA",
            source=BookingSource.reception,
        )
    )
    other = make_practice(db_session, "B")
    theirs = Patient(
        practice_id=other.id, first_name="X", last_name="Y", date_of_birth=DAY.replace(year=1980, day=1)
    )
    db_session.add(theirs)
    db_session.flush()
    db_session.add(WaitlistEntry(practice_id=other.id, patient_id=theirs.id, from_day=DAY, to_day=DAY))
    nurse = db_session.query(StaffUser).filter_by(email="nurse@a.test").one()
    db_session.commit()
    waits(db_session, team, person(db_session, team, "Z"), practitioner_id=nurse.id)
    assert opened(db_session, team) is None


def test_not_in_the_last_hour_and_an_offer_ends_when_the_visit_would_start(db_session, team):
    waits(db_session, team, person(db_session, team, "A"))
    assert opened(db_session, team, now=at(7, 1)) is None
    o = opened(db_session, team, now=at(6, 59))
    assert o is not None and o.expires_at == at(7, 29)


def cancel(client, h, appt):
    return client.post(f"/portal/appointments/{appt['id']}/cancel", headers=h["sarah"])


def test_cancelling_or_moving_offers_the_time_to_someone_else(client, db_session, practice, team):
    sarah = db_session.get(Patient, team["sarah_id"])
    waits(db_session, team, sarah, created_at=datetime.now(timezone.utc) - timedelta(days=1))
    a, b = (waits(db_session, team, person(db_session, team, n)) for n in "AB")
    one, two = book(client, team, at(8)).json(), book(client, team, at(8, 30)).json()
    cancel(client, team, one)
    offers = db_session.query(WaitlistOffer).all()
    # Not to Sarah, who just gave it up.
    assert [(o.entry_id, o.starts_at) for o in offers] == [(a.id, at(8))]
    client.post(
        f"/portal/appointments/{two['id']}/move",
        headers=team["sarah"],
        json={"starts_at": at(8, 45).isoformat()},
    )
    offers = db_session.query(WaitlistOffer).order_by(WaitlistOffer.starts_at).all()
    assert [(o.entry_id, o.starts_at) for o in offers] == [(a.id, at(8)), (b.id, at(8, 30))]


def test_reception_cancelling_or_moving_offers_it_too(client, db_session, team):
    a, b = (waits(db_session, team, person(db_session, team, n)) for n in "AB")
    one, two = book(client, team, at(8)).json(), book(client, team, at(8, 30)).json()
    client.patch(f"/appointments/{one['id']}/status", json={"status": "cancelled"}, headers=team["desk"])
    client.post(
        "/appointments",
        headers=team["desk"],
        json={
            "patient_id": team["sarah_id"],
            "starts_at": at(8, 45).isoformat(),
            "practitioner_id": team["doc_id"],
            "replaces_id": two["id"],
        },
    )
    offers = db_session.query(WaitlistOffer).order_by(WaitlistOffer.starts_at).all()
    assert [(o.entry_id, o.starts_at) for o in offers] == [(a.id, at(8)), (b.id, at(8, 30))]


def join(client, h, who="sarah", **kw):
    return client.post(
        "/portal/waitlist",
        headers=h[who],
        json={"practitioner_id": h["doc_id"], "from_day": DAY.isoformat(), "to_day": DAY.isoformat(), **kw},
    )


def answer(client, h, offer, what="accept", who="sarah"):
    return client.post(f"/portal/waitlist/offers/{offer.id}/{what}", headers=h[who])


def test_a_patient_joins_and_takes_the_time(client, db_session, team, told):
    r = join(client, team, visit_type="Procedure", part_of_day="morning")
    assert r.status_code == 201, r.text
    assert join(client, team, visit_type="Procedure", part_of_day="morning").json()["id"] == r.json()["id"]
    assert db_session.query(WaitlistEntry).count() == 1
    o = opened(db_session, team, minutes=30)
    (mine,) = client.get("/portal/waitlist", headers=team["sarah"]).json()
    assert mine["offer"]["id"] == o.id and mine["status"] == "offered"
    told.clear()
    r = answer(client, team, o)
    assert r.status_code == 200, r.text
    assert (r.json()["starts_at"][:16], r.json()["duration_minutes"], r.json()["consultation_type"]) == (
        at(8).isoformat()[:16],
        30,
        "Procedure",
    )
    assert "appointment.created" in told and "waitlist.changed" in told
    # A second tap gives the same visit.
    assert answer(client, team, o).json()["id"] == r.json()["id"]
    assert db_session.query(Appointment).count() == 1
    assert client.get("/portal/waitlist", headers=team["sarah"]).json() == []


def test_reception_booked_the_time_first(client, db_session, team):
    join(client, team)
    o = opened(db_session, team)
    pid = person(db_session, team, "T").id
    assert (
        client.post(
            "/appointments",
            headers=team["desk"],
            json={
                "patient_id": pid,
                "starts_at": at(8).isoformat(),
                "practitioner_id": team["doc_id"],
                "only_if_open": True,
            },
        ).status_code
        == 201
    )
    # It isn't shown any more, and taking it from an old screen says why not.
    assert client.get("/portal/waitlist", headers=team["sarah"]).json()[0]["offer"] is None
    r = answer(client, team, o)
    assert r.status_code == 409 and "still on the waiting list" in r.json()["detail"]
    assert status(db_session, o) == "expired"
    assert client.get("/portal/waitlist", headers=team["sarah"]).json()[0]["status"] == "waiting"


def test_declining_passes_it_on(client, db_session, team):
    join(client, team)
    o = opened(db_session, team)
    b = waits(db_session, team, person(db_session, team, "B"))
    assert answer(client, team, o, "decline").status_code == 200
    assert answer(client, team, o, "decline").status_code == 200
    assert status(db_session, b) == "offered"
    assert client.get("/portal/waitlist", headers=team["sarah"]).json()[0]["status"] == "waiting"
    assert answer(client, team, o).status_code == 409


def test_leaving_the_list_passes_an_open_offer_on(client, db_session, team):
    e = join(client, team).json()
    o = opened(db_session, team)
    b = waits(db_session, team, person(db_session, team, "B"))
    assert client.post(f"/portal/waitlist/{e['id']}/cancel", headers=team["sarah"]).status_code == 204
    assert status(db_session, b) == "offered" and status(db_session, o) == "declined"
    assert answer(client, team, o).status_code == 409
    assert db_session.query(Appointment).count() == 0


def test_an_unanswered_offer_goes_to_the_next(db_session, team):
    now = datetime.now(timezone.utc)
    a, b = (waits(db_session, team, person(db_session, team, n)) for n in "AB")
    o = opened(db_session, team, now=now)
    assert waitlist.run(db_session, now + timedelta(minutes=29)) == 0
    assert waitlist.run(db_session, now + timedelta(minutes=31)) == 1
    assert status(db_session, o) == "expired" and status(db_session, a) == "waiting"
    assert status(db_session, b) == "offered"
    assert waitlist.run(db_session, now + timedelta(minutes=31)) == 0
    # Nobody is asked about the same time twice.
    assert waitlist.run(db_session, now + timedelta(minutes=62)) == 1
    assert db_session.query(WaitlistOffer).filter_by(status="open").count() == 0
    # Once the last day has passed, there is nothing left to wait for.
    waitlist.run(db_session, at(8) + timedelta(days=2))
    assert status(db_session, a) == status(db_session, b) == "expired"


def test_an_expired_offer_cannot_be_taken(client, db_session, team):
    join(client, team)
    o = opened(db_session, team)
    o.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    r = answer(client, team, o)
    assert r.status_code == 409 and "run out" in r.json()["detail"]


def test_who_sees_the_list(client, db_session, practice, team, monkeypatch):
    assert join(client, team, to_day=(DAY - timedelta(days=1)).isoformat()).status_code == 422
    assert join(client, team, practitioner_id="nope").status_code == 404
    e = join(client, team).json()
    o = opened(db_session, team)
    _, team["thabo"] = patient_token(client, practice, monkeypatch, mobile="0820000002", first_name="Thabo")
    assert join(client, team, "thabo", for_patient_id=team["sarah_id"]).status_code == 403
    assert answer(client, team, o, who="thabo").status_code == 404
    assert client.post(f"/portal/waitlist/{e['id']}/cancel", headers=team["thabo"]).status_code == 404

    (row,) = client.get("/waitlist", headers=team["desk"]).json()
    assert row["patient_name"] == "Sarah Example" and row["offer"]["id"] == o.id
    assert client.get("/waitlist", headers=team["bill"]).status_code == 403
    r = client.patch(f"/waitlist/{e['id']}", json={"part_of_day": "afternoon"}, headers=team["desk"])
    assert r.json()["part_of_day"] == "afternoon"
    r = client.post(
        "/waitlist",
        headers=team["desk"],
        json={"patient_id": team["sarah_id"], "from_day": DAY.isoformat(), "to_day": DAY.isoformat()},
    )
    assert r.status_code == 201 and r.json()["practitioner_id"] is None
    assert client.post(f"/waitlist/{r.json()['id']}/cancel", headers=team["desk"]).status_code == 204
    # Reception takes the time for a patient who phones back.
    r = client.post(f"/waitlist/offers/{o.id}/accept", headers=team["desk"])
    assert r.status_code == 200 and r.json()["source"] == "phone_call"

    other = make_practice(db_session, "B")
    theirs = Patient(
        practice_id=other.id, first_name="X", last_name="Y", date_of_birth=DAY.replace(year=1980, day=1)
    )
    db_session.add(theirs)
    db_session.flush()
    x = WaitlistEntry(practice_id=other.id, patient_id=theirs.id, from_day=DAY, to_day=DAY)
    db_session.add(x)
    db_session.commit()
    assert (
        client.patch(f"/waitlist/{x.id}", json={"part_of_day": "any"}, headers=team["desk"]).status_code
        == 404
    )
    assert client.post(f"/waitlist/{x.id}/cancel", headers=team["desk"]).status_code == 404


def test_two_people_accept_the_same_time_at_once(own_db):
    """Real connections. Whatever offers exist, one person gets the time."""
    with own_db() as db:
        pr = Practice(name="P")
        db.add(pr)
        db.flush()
        doc = StaffUser(
            practice_id=pr.id, email="d@x.test", full_name="Dr D", role=Role.doctor, password_hash="x"
        )
        db.add(doc)
        db.flush()
        db.add(
            PractitionerSchedule(
                practice_id=pr.id,
                practitioner_id=doc.id,
                weekday=DAY.weekday(),
                start_time=time(8),
                end_time=time(9),
            )
        )
        offers = []
        for n in "ABCD":
            p = Patient(
                practice_id=pr.id, first_name=n, last_name=n, date_of_birth=DAY.replace(year=1980, day=1)
            )
            db.add(p)
            db.flush()
            e = WaitlistEntry(practice_id=pr.id, patient_id=p.id, from_day=DAY, to_day=DAY, status="offered")
            db.add(e)
            db.flush()
            o = WaitlistOffer(
                practice_id=pr.id,
                entry_id=e.id,
                practitioner_id=doc.id,
                starts_at=at(8),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=20),
            )
            db.add(o)
            db.flush()
            offers.append(o.id)
        db.commit()
        doc_id = doc.id
    start, won, lost = threading.Barrier(4), [], []

    def take(offer_id):
        from fastapi import HTTPException

        with own_db() as db:
            o = db.get(WaitlistOffer, offer_id)
            start.wait()
            try:
                won.append(waitlist.accept(db, o, "patient:x", BookingSource.patient_app).id)
                db.commit()
            except HTTPException as e:
                lost.append(e.detail)

    threads = [threading.Thread(target=take, args=(o,)) for o in offers]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(won) == 1 and len(lost) == 3 and all("just been taken" in d for d in lost)
    with own_db() as db:
        assert db.query(Appointment).filter_by(practitioner_id=doc_id).count() == 1
        assert sorted(e.status for e in db.query(WaitlistEntry)) == [
            "booked",
            "waiting",
            "waiting",
            "waiting",
        ]


def test_two_cancellations_at_once_make_one_offer(own_db):
    with own_db() as db:
        pr = Practice(name="P")
        db.add(pr)
        db.flush()
        doc = StaffUser(
            practice_id=pr.id, email="d@x.test", full_name="Dr D", role=Role.doctor, password_hash="x"
        )
        db.add(doc)
        db.flush()
        db.add(
            PractitionerSchedule(
                practice_id=pr.id,
                practitioner_id=doc.id,
                weekday=DAY.weekday(),
                start_time=time(8),
                end_time=time(9),
            )
        )
        for n in "AB":
            p = Patient(
                practice_id=pr.id, first_name=n, last_name=n, date_of_birth=DAY.replace(year=1980, day=1)
            )
            db.add(p)
            db.flush()
            db.add(WaitlistEntry(practice_id=pr.id, patient_id=p.id, from_day=DAY, to_day=DAY))
        db.commit()
        doc_id = doc.id
    start = threading.Barrier(3)

    def free_up():
        with own_db() as db:
            start.wait()
            waitlist.offer_slot(db, doc_id, at(8), 15)
            db.commit()

    threads = [threading.Thread(target=free_up) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    with own_db() as db:
        assert db.query(WaitlistOffer).count() == 1
