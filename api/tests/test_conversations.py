"""Patients and the practice write to each other, and nothing waits unseen."""

import threading
from datetime import date, datetime, time, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import conversations
from app.models import (
    AuditLog,
    Conversation,
    ConversationMessage,
    DayOff,
    OutboundMessage,
    Patient,
    PractitionerSchedule,
    Role,
    StaffUser,
    Task,
)
from app.working_hours import add_working_hours

from .conftest import login, make_practice, make_staff, patient_token
from .test_clinical_billing import setup_team
from .test_jobs import own_db  # noqa: F401  (fixture)
from .test_messages import expo, patient, phone  # noqa: F401  (fixture)

QUESTION = "Can someone tell me about the wheelchair entrance?"


@pytest.fixture()
def team(client, db_session, practice):
    return setup_team(client, db_session, practice)


@pytest.fixture()
def sarah(client, practice, monkeypatch):
    return patient_token(client, practice, monkeypatch)


def child(db, practice, parent_id, name="Lily"):
    p = patient(
        db, practice, first_name=name, last_name="Example", mobile_number=None, guardian_patient_id=parent_id
    )
    db.commit()
    return p


def write(client, h, topic="other", body=QUESTION, status=201, **kw):
    r = client.post("/portal/conversations", json={"topic": topic, "body": body, **kw}, headers=h)
    assert r.status_code == status, r.text
    return r.json()


def reply(client, h, conv_id, body, status=201, portal=False, **kw):
    path = f"{'/portal' if portal else ''}/conversations/{conv_id}/messages"
    r = client.post(path, json={"body": body, **kw}, headers=h)
    assert r.status_code == status, r.text
    return r.json()


def inbox(client, h, **params):
    r = client.get("/conversations", params=params, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def open_tasks(db):
    return list(db.scalars(select(Task).where(Task.status.in_(("open", "in_progress"))).order_by(Task.kind)))


# --- who sees what -----------------------------------------------------------


def test_a_question_reaches_reception_and_the_answer_reaches_the_patient(client, db_session, team, sarah):
    _, h = sarah
    conv = write(client, h)
    assert conv["status"] == "open" and conv["waiting"] is True
    assert [m["sender"] for m in conv["messages"]] == ["patient", "assistant"]
    row = inbox(client, team["desk"], status="waiting")[0]
    assert (row["patient_name"], row["topic"], row["needs_staff"], row["unread"]) == (
        "Sarah Example",
        "other",
        True,
        1,
    )
    assert row["preview"] == QUESTION  # not the automatic reply after it
    assert client.get("/conversations/summary", headers=team["desk"]).json()["waiting"] == 1
    client.get(f"/conversations/{conv['id']}", headers=team["desk"])
    assert inbox(client, team["desk"])[0]["unread"] == 0

    reply(client, team["desk"], conv["id"], "It is at the side, next to the parking.")
    assert inbox(client, team["desk"], status="waiting") == []
    seen = client.get("/portal/conversations", headers=h).json()
    assert [(c["unread"], c["waiting"]) for c in seen] == [(1, False)]
    detail = client.get(f"/portal/conversations/{conv['id']}", headers=h).json()
    assert detail["messages"][-1]["body"] == "It is at the side, next to the parking."
    assert detail["messages"][-1]["sender"] == "staff"
    assert client.get("/portal/conversations", headers=h).json()[0]["unread"] == 0
    actions = {
        a for (a,) in db_session.execute(select(AuditLog.action).where(AuditLog.entity == "conversation"))
    }
    assert {"create", "reply"} <= actions


@pytest.mark.parametrize(
    "topic,sees",
    [
        ("other", {"doc", "nurse", "mgr", "desk"}),
        ("booking", {"doc", "nurse", "mgr", "desk"}),
        ("directions_hours", {"doc", "nurse", "mgr", "desk"}),
        ("account", {"doc", "nurse", "mgr", "desk", "bill"}),
        ("results_or_medical", {"doc", "nurse"}),
        ("repeat_prescription", {"doc", "nurse"}),
    ],
)
def test_each_role_sees_only_its_own_topics(client, team, sarah, topic, sees):
    conv = write(client, sarah[1], topic)
    for who, h in team.items():
        allowed = who in sees
        assert bool(inbox(client, h)) is allowed, who
        assert client.get(f"/conversations/{conv['id']}", headers=h).status_code == (
            200 if allowed else 404
        ), who
        assert client.get("/conversations/summary", headers=h).json()["waiting"] == int(allowed), who
        if not allowed:
            reply(client, h, conv["id"], "Hello", status=404)
            for action in ("close", "assign", "topic", "task"):
                body = {"topic": "other", "title": "x"}
                assert (
                    client.post(f"/conversations/{conv['id']}/{action}", json=body, headers=h).status_code
                    == 404
                )
            assert client.get("/conversations", params={"topic": topic}, headers=h).json() == []


def test_another_practice_sees_nothing(client, db_session, team, sarah, practice):
    conv = write(client, sarah[1])
    other = make_practice(db_session, "B")
    make_staff(db_session, other, "rec@b.test")
    b = login(client, "rec@b.test")
    assert inbox(client, b) == []
    assert client.get(f"/conversations/{conv['id']}", headers=b).status_code == 404
    reply(client, b, conv["id"], "Hello", status=404)
    for action in ("close", "assign", "topic", "task"):
        body = {"topic": "booking", "title": "x"}
        assert client.post(f"/conversations/{conv['id']}/{action}", json=body, headers=b).status_code == 404
    r = client.post(
        "/conversations", json={"patient_id": sarah[0]["id"], "topic": "other", "body": "Hi"}, headers=b
    )
    assert r.status_code == 404
    stranger = db_session.scalar(select(StaffUser).where(StaffUser.email == "rec@b.test"))
    r = client.post(
        f"/conversations/{conv['id']}/assign", json={"assigned_to_id": stranger.id}, headers=team["desk"]
    )
    assert r.status_code == 404


def test_patients_reach_only_their_own_family(client, db_session, practice, team, sarah, monkeypatch):
    me, h = sarah
    lily = child(db_session, practice, me["id"])
    conv = write(client, h, about_id=lily.id)
    assert conv["patient_name"] == "Lily Example"
    assert inbox(client, team["desk"])[0]["patient_name"] == "Lily Example"
    detail = client.get(f"/conversations/{conv['id']}", headers=team["desk"]).json()
    assert detail["messages"][0]["sender_name"] == "Sarah Example"

    thabo, th = patient_token(client, practice, monkeypatch, mobile="0820000003", first_name="Thabo")
    assert client.get("/portal/conversations", headers=th).json() == []
    assert client.get(f"/portal/conversations/{conv['id']}", headers=th).status_code == 404
    reply(client, th, conv["id"], "Hello", status=404, portal=True)
    write(client, th, about_id=lily.id, status=404)
    assert client.get("/portal/conversations").status_code == 401
    assert client.get("/conversations", headers=h).status_code == 401  # a patient is not staff


def test_start_is_what_other_sections_call(db_session, practice):
    p = patient(db_session, practice)
    db_session.commit()
    conv = conversations.start(db_session, p, "booking", "  Please keep my file ready  ", about_id=None)
    db_session.rollback()
    assert db_session.scalars(select(Conversation)).all() == []  # the caller commits
    conv = conversations.start(db_session, p, "booking", "  Please keep my file ready  ")
    db_session.commit()
    first = db_session.scalars(select(ConversationMessage).order_by(ConversationMessage.created_at)).first()
    assert (conv.patient_id, conv.topic, first.body) == (p.id, "booking", "Please keep my file ready")
    with pytest.raises(HTTPException):
        conversations.start(db_session, p, "gossip", "Hello")


# --- what can be written -----------------------------------------------------


def test_odd_messages(client, team, sarah):
    _, h = sarah
    for empty in ("", "   \n ", "\u200b\u200b", "\x00"):
        write(client, h, body=empty, status=422)
    write(client, h, body="a" * 2001, status=422)
    conv = write(client, h, body="  " + "a" * 2000 + "  ")
    assert len(conv["messages"][0]["body"]) == 2000
    html = "<script>alert('x')</script> & <b>bold</b>"
    r = client.post(
        "/portal/conversations",
        headers={**h, "Content-Type": "application/json"},
        content='{"topic": "other", "body": "zero\\u0000 end"}',
    )
    assert r.status_code == 201 and r.json()["messages"][0]["body"] == "zero end"
    assert write(client, h, body=html)["messages"][0]["body"] == html
    write(client, h, topic="gossip", status=422)
    reply(client, team["desk"], conv["id"], " ", status=422)


def test_a_double_tap_makes_one_of_everything(client, db_session, team, sarah, expo):  # noqa: F811
    me, h = sarah
    phone(db_session, db_session.get(Patient, me["id"]))
    a, b = (write(client, h, request_id="tap-1") for _ in range(2))
    assert a["id"] == b["id"] and len(b["messages"]) == 2
    for _ in range(2):
        out = reply(client, h, a["id"], "And the lift?", portal=True, request_id="tap-2")
    assert [m["body"] for m in out["messages"]].count("And the lift?") == 1
    for _ in range(2):
        out = reply(client, team["desk"], a["id"], "Side door.", request_id="tap-3")
    assert [m["body"] for m in out["messages"]].count("Side door.") == 1
    assert len(expo.sent) == 1
    new = {"patient_id": me["id"], "topic": "booking", "body": "Please phone us", "request_id": "tap-4"}
    ids = {client.post("/conversations", json=new, headers=team["desk"]).json()["id"] for _ in range(2)}
    assert len(ids) == 1 and len(expo.sent) == 2


def test_twenty_messages_an_hour(client, db_session, practice, team, sarah):
    me, h = sarah
    conv = write(client, h)
    for i in range(19):
        reply(client, h, conv["id"], f"Message {i}", portal=True)
    r = client.post(f"/portal/conversations/{conv['id']}/messages", json={"body": "One more"}, headers=h)
    assert r.status_code == 429 and "phone the practice" in r.json()["detail"]
    lily = child(db_session, practice, me["id"])
    write(client, h, about_id=lily.id, status=429)  # the limit is the writer's
    # Someone in danger always gets the emergency numbers.
    assert "10177" in reply(client, h, conv["id"], "I can't breathe", portal=True)["messages"][-1]["body"]
    old = datetime.now(timezone.utc) - timedelta(minutes=61)
    for m in db_session.scalars(select(ConversationMessage)):
        m.created_at = old
    db_session.commit()
    reply(client, h, conv["id"], "An hour later", portal=True)


# --- notifications -----------------------------------------------------------


def test_the_push_says_only_that_there_is_a_message(client, db_session, practice, team, sarah, expo):  # noqa: F811
    me, h = sarah
    phone(db_session, db_session.get(Patient, me["id"]))
    lily = child(db_session, practice, me["id"])
    conv = write(client, h, "results_or_medical", "Lily's rash is back", about_id=lily.id)
    assert expo.sent == []  # the automatic reply is already on the screen
    reply(client, team["nurse"], conv["id"], "The HIV test was negative")
    (sent,) = expo.sent
    assert sent["body"].startswith("You have a new message from Practice A")
    assert sent["data"] == {"type": "conversation", "conversation_id": conv["id"]}
    for secret in ("HIV", "rash", "Lily", "medical"):
        assert secret not in sent["title"] + sent["body"]
    m = db_session.scalar(select(OutboundMessage).where(OutboundMessage.patient_id == lily.id))
    assert "HIV" not in m.body
    # The conversation itself shows it, so the list of notices doesn't repeat it.
    assert client.get("/portal/notifications", headers=h).json() == []


# --- opening, closing and two people at once ----------------------------------


def test_reply_close_and_the_patient_writes_again(client, db_session, team, sarah):
    _, h = sarah
    conv = write(client, h)
    (task,) = open_tasks(db_session)
    assert (task.kind, task.assigned_role, task.dedupe_key) == (
        "patient_message",
        "receptionist",
        f"conversation:{conv['id']}",
    )
    assert task.link == f"/messages?id={conv['id']}" and task.due_at
    reply(client, h, conv["id"], "Hello? Is it near the lift?", portal=True)
    assert len(open_tasks(db_session)) == 1  # still one task, and its deadline stays
    reply(client, team["desk"], conv["id"], "Yes, next to it.")
    assert open_tasks(db_session) == []
    db_session.refresh(task)
    assert task.status == "done" and "desk@a.test" in task.outcome
    for _ in range(2):
        assert (
            client.post(f"/conversations/{conv['id']}/close", headers=team["desk"]).json()["status"]
            == "closed"
        )
    assert [c["id"] for c in inbox(client, team["desk"], status="closed")] == [conv["id"]]
    assert inbox(client, team["desk"], status="open") == []
    again = reply(client, h, conv["id"], "It was locked this morning", portal=True)
    assert again["status"] == "open" and again["waiting"] is True
    (new,) = open_tasks(db_session)
    assert new.id != task.id
    client.post(f"/conversations/{conv['id']}/close", headers=team["desk"])
    assert open_tasks(db_session) == []


def test_two_people_answering_at_once(client, team, sarah):
    conv = write(client, sarah[1])
    seen = client.get(f"/conversations/{conv['id']}", headers=team["desk"]).json()["messages"][-1]["id"]
    reply(client, team["mgr"], conv["id"], "It is at the side.", seen_message_id=seen)
    r = client.post(
        f"/conversations/{conv['id']}/messages",
        headers=team["desk"],
        json={"body": "At the back.", "seen_message_id": seen},
    )
    assert r.status_code == 409 and "mgr@a.test has just answered" in r.json()["detail"]
    detail = client.get(f"/conversations/{conv['id']}", headers=team["desk"]).json()
    assert [m["body"] for m in detail["messages"] if m["sender"] == "staff"] == ["It is at the side."]
    reply(
        client, team["desk"], conv["id"], "And ring the bell.", seen_message_id=detail["messages"][-1]["id"]
    )


def test_two_answers_really_at_once(own_db):  # noqa: F811
    with own_db() as db:
        p = make_practice(db)
        a, b = make_staff(db, p, "a@a.test"), make_staff(db, p, "b@a.test")
        sarah = patient(db, p)
        conv = conversations.start(db, sarah, "other", QUESTION)
        db.commit()
        last = (
            db.scalars(select(ConversationMessage).order_by(ConversationMessage.created_at.desc())).first().id
        )
        ids, conv_id = [a.id, b.id], conv.id
    barrier, outcome = threading.Barrier(2), []

    def answer(staff_id):
        with own_db() as db:
            conv, user = db.get(Conversation, conv_id), db.get(StaffUser, staff_id)
            barrier.wait()
            try:
                conversations.reply_staff(db, conv, user, "Here is the answer", seen_message_id=last)
                db.commit()
                outcome.append("sent")
            except HTTPException as e:
                outcome.append(e.status_code)

    threads = [threading.Thread(target=answer, args=(i,)) for i in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(map(str, outcome)) == ["409", "sent"]


def test_one_double_tap_really_at_once(own_db):  # noqa: F811
    with own_db() as db:
        sarah_id = patient(db, make_practice(db)).id
        db.commit()
    barrier, ids = threading.Barrier(3), []

    def tap():
        with own_db() as db:
            me = db.get(Patient, sarah_id)
            barrier.wait()
            ids.append(conversations.start_from_portal(db, me, "other", QUESTION, request_id="x").id)
            db.commit()

    threads = [threading.Thread(target=tap) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    with own_db() as db:
        assert len(ids) == 3 and len(set(ids)) == 1
        assert len(db.scalars(select(Conversation)).all()) == 1
        assert len(db.scalars(select(Task)).all()) == 1


# --- passing work on ----------------------------------------------------------


def test_reception_passes_a_medical_question_to_the_nurses(client, db_session, team, sarah):
    conv = write(client, sarah[1])
    due = open_tasks(db_session)[0].due_at
    r = client.post(
        f"/conversations/{conv['id']}/topic", json={"topic": "results_or_medical"}, headers=team["desk"]
    )
    assert r.status_code == 204
    assert client.get(f"/conversations/{conv['id']}", headers=team["desk"]).status_code == 404
    (task,) = open_tasks(db_session)
    assert (task.kind, task.assigned_role, task.due_at) == ("medical_message", "nurse", due)
    assert [t["kind"] for t in client.get("/tasks", headers=team["nurse"]).json()] == ["medical_message"]
    assert client.get("/tasks", headers=team["mgr"]).json() == []
    # What was said to a nurse never comes back to reception.
    r = client.post(f"/conversations/{conv['id']}/topic", json={"topic": "booking"}, headers=team["nurse"])
    assert r.status_code == 422 and "doctors and nurses" in r.json()["detail"]
    assert (
        client.post(
            f"/conversations/{conv['id']}/topic", json={"topic": "repeat_prescription"}, headers=team["nurse"]
        ).status_code
        == 204
    )


def test_a_practice_without_a_nurse(client, db_session, practice, sarah):
    make_staff(db_session, practice, "doc@a.test", Role.doctor)
    write(client, sarah[1], "results_or_medical")
    assert open_tasks(db_session)[0].assigned_role == "doctor"


def test_giving_a_conversation_to_someone(client, db_session, team, sarah):
    conv = write(client, sarah[1])
    ids = {u.email.split("@")[0]: u.id for u in db_session.scalars(select(StaffUser))}
    path = f"/conversations/{conv['id']}/assign"
    r = client.post(path, json={"assigned_to_id": ids["mgr"]}, headers=team["desk"])
    assert r.status_code == 200 and r.json()["assigned_to_name"] == "mgr@a.test"
    assert open_tasks(db_session)[0].assigned_to_id == ids["mgr"]
    assert len(inbox(client, team["mgr"], mine=True)) == 1 and inbox(client, team["desk"], mine=True) == []
    r = client.post(path, json={"assigned_to_id": ids["bill"]}, headers=team["desk"])
    assert r.status_code == 422
    r = client.post(path, json={"assigned_to_id": None}, headers=team["desk"])
    assert r.json()["assigned_to_id"] is None and open_tasks(db_session)[0].assigned_to_id is None
    client.post(path, json={"assigned_to_id": ids["desk"]}, headers=team["desk"])
    client.post(
        f"/conversations/{conv['id']}/topic", json={"topic": "results_or_medical"}, headers=team["desk"]
    )
    assert open_tasks(db_session)[0].assigned_to_id is None  # reception can't hold a medical one


def test_a_task_from_a_conversation(client, db_session, team, sarah):
    me, h = sarah
    conv = write(client, h)
    path = f"/conversations/{conv['id']}/task"
    body = {"title": "Order a ramp", "assigned_role": "practice_manager", "request_id": "r"}
    for _ in range(2):
        assert client.post(path, json=body, headers=team["desk"]).status_code == 201
    t = db_session.scalar(select(Task).where(Task.title == "Order a ramp"))
    assert (t.kind, t.patient_id, t.link) == ("general", me["id"], f"/messages?id={conv['id']}")
    assert len(open_tasks(db_session)) == 2
    assert client.post(path, json={"title": " "}, headers=team["desk"]).status_code == 422
    med = write(client, h, "results_or_medical", "About my last visit")
    path = f"/conversations/{med['id']}/task"
    client.post(path, json={"title": "Check the script", "assigned_role": "doctor"}, headers=team["nurse"])
    client.post(path, json={"title": "Book Sarah in", "assigned_role": "receptionist"}, headers=team["nurse"])
    a = db_session.scalar(select(Task).where(Task.title == "Check the script"))
    b = db_session.scalar(select(Task).where(Task.title == "Book Sarah in"))
    assert (a.kind, b.kind, b.link) == ("clinical", "general", f"/patients/{me['id']}")


def test_staff_write_first(client, db_session, practice, team, sarah, expo):  # noqa: F811
    me, h = sarah
    phone(db_session, db_session.get(Patient, me["id"]))
    new = {"patient_id": me["id"], "topic": "booking", "body": "Dr Patel is away on Friday."}
    r = client.post("/conversations", json=new, headers=team["desk"])
    assert r.status_code == 201 and r.json()["needs_staff"] is False
    assert open_tasks(db_session) == [] and len(expo.sent) == 1
    assert client.get("/portal/conversations", headers=h).json()[0]["unread"] == 1
    # The answer goes to a person, not to the automatic reply.
    out = reply(client, h, r.json()["id"], "What time do you open on Monday?", portal=True)
    assert [m["sender"] for m in out["messages"]] == ["staff", "patient"] and out["waiting"]
    r = client.post("/conversations", json={**new, "topic": "results_or_medical"}, headers=team["desk"])
    assert r.status_code == 403
    r = client.post("/conversations", json={**new, "topic": "booking"}, headers=team["bill"])
    assert r.status_code == 403
    pieter = patient(
        db_session, practice, first_name="Pieter", mobile_number=None, contact_channel="in_person"
    )
    db_session.commit()
    r = client.post("/conversations", json={**new, "patient_id": pieter.id}, headers=team["desk"])
    assert r.status_code == 422 and "cellphone number" in r.json()["detail"]
    lily = child(db_session, practice, me["id"])
    assert (
        client.post("/conversations", json={**new, "patient_id": lily.id}, headers=team["desk"]).status_code
        == 201
    )


# --- working hours ------------------------------------------------------------

MONDAY = date(2026, 5, 4)


def sa(day, hh, mm=0):
    return datetime.combine(day, time(hh, mm), tzinfo=timezone(timedelta(hours=2)))


def test_four_working_hours(db_session, practice):
    def due(start):
        return add_working_hours(db_session, practice.id, start, 4)

    # Nobody has set hours yet: ordinary office hours.
    assert due(sa(MONDAY, 9)) == sa(MONDAY, 13)
    a = make_staff(db_session, practice, "a@a.test", Role.doctor)
    b = make_staff(db_session, practice, "b@a.test", Role.doctor)
    gone = make_staff(db_session, practice, "gone@a.test", Role.doctor)
    gone.is_active = False
    for who, weekday, start, end in ((a, 0, 8, 12), (b, 0, 11, 14), (a, 2, 8, 17), (gone, 1, 8, 17)):
        db_session.add(
            PractitionerSchedule(
                practice_id=practice.id,
                practitioner_id=who.id,
                weekday=weekday,
                start_time=time(start),
                end_time=time(end),
                slot_minutes=15,
            )
        )
    db_session.commit()
    wednesday = MONDAY + timedelta(days=2)
    assert due(sa(MONDAY, 6)) == sa(MONDAY, 12)
    assert due(sa(MONDAY, 9)) == sa(MONDAY, 13)  # overlapping hours count once
    assert due(sa(MONDAY, 12)) == sa(wednesday, 10)  # Tuesday nobody works
    assert due(sa(MONDAY, 20)) == sa(wednesday, 12)
    db_session.add(DayOff(practice_id=practice.id, first_day=wednesday, last_day=wednesday))
    db_session.commit()
    assert due(sa(MONDAY, 20)) == sa(MONDAY + timedelta(days=7), 12)
    db_session.add(DayOff(practice_id=practice.id, first_day=MONDAY, last_day=MONDAY + timedelta(days=90)))
    db_session.commit()
    assert due(sa(MONDAY, 20)) > sa(MONDAY, 20)  # closed for months: still a time, never a hang
