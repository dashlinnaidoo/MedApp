"""The practice's work queue."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import AuditLog, Patient, Role, StaffUser, Task, TaskEvent
from app.tasks import close_tasks, escalate_overdue, open_task, open_tasks_for

from .conftest import login, make_practice, make_staff
from .test_clinical_billing import booked_patient, setup_team


def move(db, practice, key="move_booking:1", **kw):
    t = open_task(
        db, practice.id, "move_booking", "Move Joseph's booking", role="receptionist", dedupe_key=key, **kw
    )
    db.commit()
    return t


def titles(client, headers, **params):
    r = client.get("/tasks", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return [t["title"] for t in r.json()]


def staff(db, email):
    return db.scalar(select(StaffUser).where(StaffUser.email == email))


def test_the_same_event_twice_makes_one_task(db_session, practice):
    a = move(db_session, practice)
    b = move(db_session, practice, detail="Dr Patel is away")
    assert a.id == b.id and b.detail == "Dr Patel is away"
    # Twice in one go, before anything is committed.
    x = open_task(db_session, practice.id, "general", "Call", role="receptionist", dedupe_key="k")
    y = open_task(db_session, practice.id, "general", "Call", role="receptionist", dedupe_key="k")
    assert x is y
    assert db_session.query(Task).count() == 2


def test_the_same_key_in_two_practices_is_two_tasks(db_session, practice):
    other = make_practice(db_session, "Practice B")
    assert move(db_session, practice).id != move(db_session, other).id
    assert close_tasks(db_session, practice.id, "move_booking:1", outcome="Moved") == 1
    assert db_session.query(Task).filter_by(status="open").one().practice_id == other.id


def test_reopening_after_done_makes_a_new_task(db_session, practice):
    a = move(db_session, practice)
    assert close_tasks(db_session, practice.id, "move_booking:1", outcome="Moved") == 1
    assert close_tasks(db_session, practice.id, "move_booking:1", outcome="Moved") == 0
    db_session.commit()
    assert (a.status, a.outcome, a.completed_by) == ("done", "Moved", "system") and a.completed_at
    assert move(db_session, practice).id != a.id
    assert db_session.query(TaskEvent).filter_by(task_id=a.id, action="done").count() == 1


def test_unknown_kinds_are_refused(db_session, practice):
    with pytest.raises(ValueError, match="KINDS"):
        open_task(db_session, practice.id, "nonsense", "x", role="doctor")


def test_each_role_sees_its_own_work(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    nurse = staff(db_session, "nurse@a.test")
    move(db_session, practice)
    open_task(db_session, practice.id, "result_review", "Review FBC", role="doctor", priority="urgent")
    open_task(db_session, practice.id, "general", "Order swabs", role="receptionist", assigned_to_id=nurse.id)
    db_session.commit()

    assert titles(client, h["desk"]) == ["Move Joseph's booking", "Order swabs"]
    assert titles(client, h["doc"]) == ["Review FBC"]
    assert titles(client, h["nurse"]) == ["Order swabs"]
    assert titles(client, h["bill"]) == []
    # The manager sees everything except clinical work.
    assert titles(client, h["mgr"]) == ["Move Joseph's booking", "Order swabs"]
    # "Mine" leaves out work a colleague has.
    assert titles(client, h["desk"], mine=True) == ["Move Joseph's booking"]
    assert titles(client, h["nurse"], mine=True) == ["Order swabs"]

    clinical = db_session.query(Task).filter_by(kind="result_review").one()
    for who in ("mgr", "desk"):
        assert client.get(f"/tasks/{clinical.id}", headers=h[who]).status_code == 404
        assert (
            client.post(f"/tasks/{clinical.id}/done", json={"outcome": "x"}, headers=h[who]).status_code
            == 404
        )

    s = client.get("/tasks/summary", headers=h["desk"]).json()
    assert (s["total"], s["mine"]) == (2, 1)
    assert {k["kind"]: k["count"] for k in s["kinds"]} == {"move_booking": 1, "general": 1}


def test_a_clinical_task_given_to_reception_by_mistake_stays_hidden(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    open_task(db_session, practice.id, "result_review", "Review HIV test", role="receptionist")
    db_session.commit()
    assert titles(client, h["desk"]) == [] and titles(client, h["mgr"]) == []


def test_sorted_by_priority_then_due(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    now = datetime.now(timezone.utc)
    for title, priority, due in [
        ("low", "low", now),
        ("no date", "normal", None),
        ("later", "normal", now + timedelta(days=2)),
        ("soon", "normal", now),
        ("urgent", "urgent", None),
    ]:
        open_task(
            db_session, practice.id, "general", title, role="receptionist", priority=priority, due_at=due
        )
    db_session.commit()
    assert titles(client, h["desk"]) == ["urgent", "soon", "later", "no date", "low"]


def test_another_practices_tasks_are_not_found(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    other = make_practice(db_session, "Practice B")
    theirs = make_staff(db_session, other, "desk@b.test")
    make_staff(db_session, other, "mgr@b.test", Role.practice_manager)
    t = move(db_session, practice)
    b = login(client, "mgr@b.test")
    assert titles(client, b) == []
    assert client.get(f"/tasks/{t.id}", headers=b).status_code == 404
    for action, body in [
        ("start", {}),
        ("done", {"outcome": "x"}),
        ("cancel", {"outcome": "x"}),
        ("note", {"note": "x"}),
        ("assign", {"assigned_to_id": theirs.id}),
    ]:
        assert client.post(f"/tasks/{t.id}/{action}", json=body, headers=b).status_code == 404
    # Nor can a task be given to, or be about, someone from another practice.
    assert (
        client.post(
            f"/tasks/{t.id}/assign", json={"assigned_to_id": theirs.id}, headers=h["desk"]
        ).status_code
        == 404
    )
    p = Patient(
        practice_id=other.id, first_name="B", last_name="B", date_of_birth=datetime(1990, 1, 1).date()
    )
    db_session.add(p)
    db_session.commit()
    assert (
        client.post("/tasks", json={"title": "Call", "patient_id": p.id}, headers=h["desk"]).status_code
        == 404
    )


def test_working_through_a_task(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    t = move(db_session, practice, priority="high")
    r = client.post(f"/tasks/{t.id}/start", headers=h["desk"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "in_progress" and r.json()["assigned_to_name"] == "desk@a.test"
    client.post(f"/tasks/{t.id}/note", json={"note": "Left a voicemail"}, headers=h["desk"])
    # High and urgent tasks need a word on how they ended.
    r = client.post(f"/tasks/{t.id}/done", json={}, headers=h["desk"])
    assert r.status_code == 422 and "what was done" in r.json()["detail"]
    r = client.post(f"/tasks/{t.id}/done", json={"outcome": "Moved to Friday"}, headers=h["desk"])
    assert r.json()["status"] == "done" and r.json()["outcome"] == "Moved to Friday"
    # The second tap, or a colleague a moment later.
    assert client.post(f"/tasks/{t.id}/done", json={"outcome": "Again"}, headers=h["desk"]).status_code == 409
    assert (
        client.post(f"/tasks/{t.id}/cancel", json={"outcome": "Again"}, headers=h["mgr"]).status_code == 409
    )
    detail = client.get(f"/tasks/{t.id}", headers=h["desk"]).json()
    assert [e["action"] for e in detail["events"]] == ["opened", "started", "note", "done"]
    assert (
        detail["events"][3]["actor_name"] == "desk@a.test"
        and detail["events"][3]["note"] == "Moved to Friday"
    )
    assert titles(client, h["desk"]) == [] and titles(client, h["desk"], status="done") == [t.title]
    for status in ("finished", "all"):
        assert titles(client, h["desk"], status=status) == [t.title]
    audited = {a.action for a in db_session.query(AuditLog).filter_by(entity="task", entity_id=t.id)}
    assert {"task_opened", "task_started", "task_done"} <= audited


def test_a_task_someone_adds_by_hand(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid, appt = booked_patient(client, h)
    body = {
        "title": "Phone about the account",
        "assigned_role": "billing_admin",
        "patient_id": pid,
        "appointment_id": appt["id"],
        "request_id": "tap-1",
    }
    a = client.post("/tasks", json=body, headers=h["desk"])
    b = client.post("/tasks", json=body, headers=h["desk"])
    assert a.status_code == 201 and a.json()["id"] == b.json()["id"]
    assert a.json()["patient_name"] == "Joseph Sample"
    assert titles(client, h["bill"]) == ["Phone about the account"]
    # The person who asked for it can follow it too.
    assert titles(client, h["desk"]) == ["Phone about the account"]
    assert titles(client, h["desk"], mine=True) == []
    assert titles(client, h["mgr"], patient_id=pid, kind="general", appointment_id=appt["id"]) == [
        a.json()["title"]
    ]
    # Clinical follow-ups are for doctors and nurses, from doctors and nurses.
    body = {"title": "Repeat the potassium", "kind": "clinical", "assigned_role": "doctor"}
    assert client.post("/tasks", json=body, headers=h["desk"]).status_code == 403
    assert client.post("/tasks", json=body, headers=h["nurse"]).status_code == 201
    body["assigned_role"] = "receptionist"
    assert client.post("/tasks", json=body, headers=h["nurse"]).status_code == 422


def test_assigning(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    bill, doc = staff(db_session, "bill@a.test"), staff(db_session, "doc@a.test")
    t = move(db_session, practice)
    r = client.post(f"/tasks/{t.id}/assign", json={"assigned_to_id": bill.id}, headers=h["desk"])
    assert r.json()["assigned_to_name"] == "bill@a.test"
    assert titles(client, h["bill"], mine=True) == [t.title]
    r = client.post(f"/tasks/{t.id}/assign", json={"assigned_to_id": None}, headers=h["desk"])
    assert r.json()["assigned_to_id"] is None
    c = open_task(db_session, practice.id, "result_review", "Review", role="doctor", assigned_to_id=doc.id)
    db_session.commit()
    r = client.post(f"/tasks/{c.id}/assign", json={"assigned_to_id": bill.id}, headers=h["doc"])
    assert r.status_code == 422


def test_overdue_tasks_go_up_one_step_once(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    now = datetime.now(timezone.utc)
    desk = staff(db_session, "desk@a.test")
    late = move(db_session, practice, due_at=now - timedelta(hours=1), assigned_to_id=desk.id)
    move(db_session, practice, key="move_booking:2", due_at=now + timedelta(hours=1))
    assert escalate_overdue(db_session, now) == 1
    assert (late.priority, late.assigned_role, late.assigned_to_id) == ("high", "practice_manager", None)
    assert late.escalated_at == now
    assert escalate_overdue(db_session, now + timedelta(minutes=1)) == 0
    # Seeing the same problem again doesn't undo it.
    move(db_session, practice, due_at=now - timedelta(hours=1))
    assert (late.priority, late.assigned_role) == ("high", "practice_manager")
    assert titles(client, h["mgr"], mine=True) == [late.title]
    # Reception can still move the booking, so they can still see it.
    assert titles(client, h["desk"]).count(late.title) == 2 and len(titles(client, h["desk"], mine=True)) == 1
    assert db_session.query(TaskEvent).filter_by(task_id=late.id, action="escalated").count() == 1


def test_overdue_clinical_work_stays_with_the_doctors(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    now = datetime.now(timezone.utc)
    open_task(
        db_session,
        practice.id,
        "result_review",
        "Review",
        role="doctor",
        priority="urgent",
        due_at=now - timedelta(hours=1),
    )
    db_session.commit()
    assert escalate_overdue(db_session, now) == 1
    assert titles(client, h["doc"]) == ["Review"] and titles(client, h["mgr"]) == []


def test_no_manager_to_escalate_to(client, db_session, practice):
    """In a one-receptionist practice an overdue task must not go to nobody."""
    make_staff(db_session, practice, "desk@a.test")
    now = datetime.now(timezone.utc)
    t = move(db_session, practice, due_at=now - timedelta(hours=1))
    assert escalate_overdue(db_session, now) == 1
    assert (t.priority, t.assigned_role) == ("high", "receptionist")


def test_a_person_who_left_gives_the_task_back_to_the_role(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    make_staff(db_session, practice, "desk2@a.test")
    gone = staff(db_session, "desk2@a.test")
    t = move(db_session, practice, assigned_to_id=gone.id)
    assert titles(client, h["desk"], mine=True) == []
    r = client.patch(f"/staff/{gone.id}", json={"is_active": False}, headers=h["mgr"])
    assert r.status_code == 200
    assert titles(client, h["desk"], mine=True) == [t.title]
    out = client.get(f"/tasks/{t.id}", headers=h["desk"]).json()
    assert out["assigned_to_id"] is None and out["assigned_to_name"] == ""
    r = client.post(f"/tasks/{t.id}/assign", json={"assigned_to_id": gone.id}, headers=h["desk"])
    assert r.status_code == 422
    # A new task for someone who has left goes straight to the role.
    assert move(db_session, practice, key="move_booking:9", assigned_to_id=gone.id).assigned_to_id is None


def test_open_tasks_for_a_visit(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid, appt = booked_patient(client, h)
    t = move(db_session, practice, appointment_id=appt["id"], patient_id=pid)
    move(db_session, practice, key="move_booking:2")
    assert open_tasks_for(db_session, practice.id, appointment_id=appt["id"]) == [t]
    assert open_tasks_for(db_session, practice.id, patient_id=pid) == [t]
    other = make_practice(db_session, "Practice B")
    assert open_tasks_for(db_session, other.id, patient_id=pid) == []


def test_screens_hear_about_tasks_after_the_save(client, db_session, practice, monkeypatch):
    heard = []
    monkeypatch.setattr("app.tasks.hub.notify", lambda pid, event: heard.append((pid, event["type"])))
    open_task(db_session, practice.id, "general", "Undone", role="receptionist")
    db_session.rollback()
    db_session.commit()
    assert heard == []
    practice = make_practice(db_session, "C")
    with db_session.begin_nested():
        open_task(db_session, practice.id, "general", "Two", role="receptionist")
        open_task(db_session, practice.id, "general", "Tasks", role="receptionist")
    assert heard == []
    db_session.commit()
    assert heard == [(practice.id, "tasks.changed")]


def test_the_story_of_a_visit(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid, appt = booked_patient(client, h)
    url = f"/appointments/{appt['id']}"
    move(db_session, practice, appointment_id=appt["id"])
    open_task(
        db_session, practice.id, "clinical", "Potassium is high", role="doctor", appointment_id=appt["id"]
    )
    db_session.commit()
    client.patch(f"{url}/status", json={"status": "checked_in"}, headers=h["desk"])
    client.post(f"{url}/call", json={"room": "Room 2"}, headers=h["nurse"])
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["nurse"]).json()
    client.patch(f"/consultations/{c['id']}", json={"symptoms": "Chest pain"}, headers=h["nurse"])
    r = client.get(f"{url}/activity", headers=h["desk"])
    assert [(a["what"], a["who"]) for a in r.json()] == [
        ("Booked", "desk@a.test"),
        ("Task added: Move Joseph's booking", "MediFlow"),
        ("Checked in", "desk@a.test"),
        ("Called in to Room 2", "nurse@a.test"),
        ("Visit notes opened", "nurse@a.test"),
    ]
    assert "Chest" not in r.text and "Potassium" not in r.text
    assert "Potassium is high" in client.get(f"{url}/activity", headers=h["doc"]).text
    other = make_practice(db_session, "Practice B")
    make_staff(db_session, other, "desk@b.test")
    assert client.get(f"{url}/activity", headers=login(client, "desk@b.test")).status_code == 404


def test_people_a_task_can_go_to(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    make_staff(db_session, make_practice(db_session, "B"), "desk@b.test")
    staff(db_session, "nurse@a.test").is_active = False
    db_session.commit()
    names = [p["full_name"] for p in client.get("/tasks/people", headers=h["desk"]).json()]
    assert names == ["bill@a.test", "desk@a.test", "doc@a.test", "mgr@a.test"]
