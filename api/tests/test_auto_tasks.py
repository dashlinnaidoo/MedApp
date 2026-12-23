"""Tasks that open by themselves when something needs a person, and close when it's done."""

from datetime import date, datetime, timedelta, timezone

from app.models import DayOff, Patient, StaffUser, Task
from app.tasks import sweep_tasks

from .conftest import add_all_day_schedule, make_practice
from .test_clinical_billing import booked_patient, setup_team

DAY = timedelta(days=1)


def tasks(db, kind):
    db.expire_all()
    return db.query(Task).filter_by(kind=kind).order_by(Task.created_at).all()


def at(days):
    return (datetime.now(timezone.utc) + DAY * days).replace(hour=8, minute=0, second=0, microsecond=0)


FBC = {"kind": "lab", "taken_on": date.today().isoformat(), "panel": "FBC (full blood count)"}


def add_result(client, h, pid, who="nurse", hb=13.5):
    r = client.post(
        f"/patients/{pid}/results", json={**FBC, "values": [{"code": "hb", "value": hb}]}, headers=h[who]
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_a_result_opens_a_review_task_and_reviewing_closes_it(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid, _ = booked_patient(client, h)
    ok, bad = add_result(client, h, pid), add_result(client, h, pid, hb=3.0)
    assert bad["finding"] == "urgent"
    a, b = tasks(db_session, "result_review")
    assert (a.dedupe_key, a.assigned_role, a.priority) == (f"result_review:{ok['id']}", "doctor", "normal")
    assert b.priority == "urgent" and b.patient_id == pid and "Joseph Sample" in b.title
    client.post(f"/results/{ok['id']}/review", headers=h["doc"])
    client.post(
        f"/results/{bad['id']}/release",
        json={"patient_flag": "no_action", "patient_note": "ok"},
        headers=h["doc"],
    )
    assert [t.status for t in tasks(db_session, "result_review")] == ["done", "done"]
    assert client.get(f"/tasks/{a.id}", headers=h["doc"]).json()["events"][-1]["actor_name"] == "doc@a.test"


def test_a_doctors_own_result_needs_no_task_and_a_removed_one_closes_it(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid, _ = booked_patient(client, h)
    add_result(client, h, pid, who="doc")
    assert tasks(db_session, "result_review") == []
    r = add_result(client, h, pid)
    client.post(f"/results/{r['id']}/remove", json={"reason": "Wrong patient"}, headers=h["nurse"])
    assert tasks(db_session, "result_review")[0].status == "done"


def _away(client, db, practice, h, days=3):
    """A patient booked with a doctor who then takes that day off."""
    doc = db.query(StaffUser).filter_by(email="doc@a.test").one()
    add_all_day_schedule(db, practice, doc)
    when = at(days)
    pid = client.post(
        "/patients",
        json={
            "first_name": "T",
            "last_name": "N",
            "date_of_birth": "1985-01-01",
            "mobile_number": "0820000003",
        },
        headers=h["desk"],
    ).json()["patient"]["id"]
    appt = client.post(
        "/appointments",
        json={"patient_id": pid, "practitioner_id": doc.id, "starts_at": when.isoformat()},
        headers=h["desk"],
    ).json()
    db.add(
        DayOff(practice_id=practice.id, practitioner_id=doc.id, first_day=when.date(), last_day=when.date())
    )
    db.commit()
    return doc, pid, appt


def test_a_booking_to_move(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    doc, pid, appt = _away(client, db_session, practice, h)
    assert sweep_tasks(db_session) == 1
    assert sweep_tasks(db_session) == 0
    (t,) = tasks(db_session, "move_booking")
    assert (t.dedupe_key, t.assigned_role, t.appointment_id) == (
        f"move_booking:{appt['id']}",
        "receptionist",
        appt["id"],
    )
    # Moving it closes the task there and then.
    r = client.post(
        "/appointments",
        json={
            "patient_id": pid,
            "practitioner_id": doc.id,
            "replaces_id": appt["id"],
            "starts_at": at(4).isoformat(),
        },
        headers=h["desk"],
    )
    assert r.status_code == 201, r.text
    (t,) = tasks(db_session, "move_booking")
    assert t.status == "done"
    assert sweep_tasks(db_session) == 0


def test_cancelling_closes_it_and_so_does_the_doctor_coming_back(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    _, _, appt = _away(client, db_session, practice, h)
    sweep_tasks(db_session)
    client.patch(f"/appointments/{appt['id']}/status", json={"status": "cancelled"}, headers=h["desk"])
    assert tasks(db_session, "move_booking")[0].status == "done"

    client.patch(f"/appointments/{appt['id']}/status", json={"status": "booked"}, headers=h["desk"])
    assert sweep_tasks(db_session) == 1
    db_session.query(DayOff).delete()
    db_session.commit()
    assert sweep_tasks(db_session) == 1  # one closed
    assert [t.status for t in tasks(db_session, "move_booking")] == ["done", "done"]


def four_days_before():
    """Closer to the visit the medical aid is part of the "prepare_visit" task (test_readiness)."""
    return datetime.now(timezone.utc) - DAY * 4


def test_medical_aid_to_verify(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid, appt = booked_patient(client, h)
    far = client.post(
        "/patients",
        json={
            "first_name": "F",
            "last_name": "F",
            "date_of_birth": "1980-01-01",
            "medical_aid_scheme": "Demo",
            "medical_aid_number": "M2",
            "mobile_number": "0820000009",
        },
        headers=h["desk"],
    ).json()["patient"]["id"]
    client.post("/appointments", json={"patient_id": far, "starts_at": at(9).isoformat()}, headers=h["desk"])
    private = client.post(
        "/patients",
        json={
            "first_name": "P",
            "last_name": "P",
            "date_of_birth": "1980-01-01",
            "mobile_number": "0820000008",
        },
        headers=h["desk"],
    ).json()
    client.post(
        "/appointments",
        json={"patient_id": private["patient"]["id"], "starts_at": at(2).isoformat()},
        headers=h["desk"],
    )
    assert sweep_tasks(db_session, four_days_before()) == 1
    (t,) = tasks(db_session, "verify_aid")
    assert (t.dedupe_key, t.patient_id) == (f"verify_aid:{appt['id']}", pid)
    client.post(f"/patients/{pid}/medical-aid/verify", json={"verified": True}, headers=h["desk"])
    assert tasks(db_session, "verify_aid")[0].status == "done"
    # New details need checking again.
    client.patch(f"/patients/{pid}", json={"medical_aid_number": "M9"}, headers=h["desk"])
    assert sweep_tasks(db_session, four_days_before()) == 1


def test_a_task_somebody_dismissed_does_not_come_back(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    booked_patient(client, h)
    sweep_tasks(db_session, four_days_before())
    (t,) = tasks(db_session, "verify_aid")
    client.post(f"/tasks/{t.id}/cancel", json={"outcome": "Paying cash"}, headers=h["desk"])
    assert sweep_tasks(db_session, four_days_before()) == 0
    assert len(tasks(db_session, "verify_aid")) == 1


def test_the_sweep_leaves_other_tasks_and_practices_alone(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    booked_patient(client, h)
    other = make_practice(db_session, "B")
    db_session.add(
        Patient(practice_id=other.id, first_name="X", last_name="Y", date_of_birth=date(1990, 1, 1))
    )
    db_session.add(
        Task(practice_id=other.id, kind="move_booking", title="By hand", assigned_role="receptionist")
    )
    db_session.commit()
    sweep_tasks(db_session, four_days_before())
    assert {t.practice_id for t in tasks(db_session, "verify_aid")} == {practice.id}
    assert tasks(db_session, "move_booking")[0].status == "open"
