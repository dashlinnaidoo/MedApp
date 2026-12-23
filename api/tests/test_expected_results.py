# ruff: noqa: F811
"""A test the doctor asked for isn't forgotten when its result never arrives."""

from datetime import datetime, timedelta, timezone

import pytest

from app import followups
from app.claims import local_day
from app.models import ExpectedResult, Role, Task

from .checkout_kit import h, signed  # noqa: F401
from .conftest import login, make_practice, make_staff

TODAY = local_day()
LAB = {
    "kind": "lab",
    "taken_on": TODAY.isoformat(),
    "panel": "Diabetes",
    "values": [{"code": "hba1c", "value": 7.1}],
}
XRAY = {
    "kind": "radiology",
    "taken_on": TODAY.isoformat(),
    "modality": "X-ray",
    "body_region": "Chest",
    "impression": "Clear",
}


def wait_for(client, h, c, description="HbA1c (diabetes)", kind="lab", days=7, who="doc", expect=201):
    r = client.post(
        f"/consultations/{c['id']}/expected-results",
        headers=h[who],
        json={"kind": kind, "description": description, "due_on": (TODAY + timedelta(days=days)).isoformat()},
    )
    assert r.status_code == expect, r.text
    return r.json()


def capture(client, h, body, pid=None, who="nurse"):
    r = client.post(f"/patients/{pid or h['sarah_id']}/results", json=body, headers=h[who])
    assert r.status_code == 201, r.text
    return r.json()


def offers(client, h, result, who="nurse"):
    r = client.get(f"/results/{result['id']}/expected", headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()


def match(client, h, e, result, expect=200, who="nurse"):
    r = client.post(f"/expected-results/{e['id']}/match", json={"result_id": result["id"]}, headers=h[who])
    assert r.status_code == expect, r.text
    return r.json()


def status(db, e):
    db.expire_all()
    return db.get(ExpectedResult, e["id"]).status


def make_late(db, e):
    db.get(ExpectedResult, e["id"]).due_on = TODAY - timedelta(days=1)
    db.commit()


def tasks(db, e, status="open"):
    db.expire_all()
    return db.query(Task).filter_by(dedupe_key=f"expected_result:{e['id']}", status=status).all()


def run(db, now=None):
    return followups.run(db, now or datetime.now(timezone.utc))


def test_a_result_is_offered_and_staff_confirm(client, h, db_session):
    c = signed(client, h)
    e = wait_for(client, h, c)
    scan = wait_for(client, h, c, "Chest X-ray", "radiology")
    result = capture(client, h, LAB)
    got = offers(client, h, result)
    assert [(x["id"], x["likely"]) for x in got] == [(e["id"], True)]
    assert status(db_session, e) == "waiting"  # nothing is matched by itself
    assert match(client, h, e, result)["status"] == "received"
    match(client, h, e, result)  # a second tap
    assert offers(client, h, result) == [] and status(db_session, scan) == "waiting"


def test_a_result_for_a_different_test(client, h, db_session):
    c = signed(client, h)
    e = wait_for(client, h, c, "Thyroid (TSH)")
    result = capture(client, h, LAB)
    [offer] = offers(client, h, result)
    assert offer["likely"] is False
    make_late(db_session, e)
    run(db_session)
    assert len(tasks(db_session, e)) == 1  # still waiting for the right one


def test_wrong_kind_or_wrong_patient(client, h, db_session):
    e = wait_for(client, h, signed(client, h))
    match(client, h, e, capture(client, h, XRAY), expect=409)
    match(client, h, e, capture(client, h, LAB, h["peter_id"]), expect=404)
    assert offers(client, h, capture(client, h, LAB, h["peter_id"])) == []
    assert status(db_session, e) == "waiting"


def test_late_results_open_one_task_for_the_nurse(client, h, db_session):
    e = wait_for(client, h, signed(client, h), days=0)
    run(db_session)
    assert tasks(db_session, e) == []  # due today isn't late yet
    make_late(db_session, e)
    run(db_session)
    run(db_session)
    [t] = tasks(db_session, e)
    assert (t.kind, t.assigned_role) == ("expected_result", "nurse")
    assert t.link == f"/patients/{h['sarah_id']}#results"
    for who, sees in (("nurse", True), ("desk", False), ("mgr", False)):
        assert (t.id in [x["id"] for x in client.get("/tasks", headers=h[who]).json()]) is sees
    match(client, h, e, capture(client, h, LAB))
    assert tasks(db_session, e) == [] and len(tasks(db_session, e, "done")) == 1


def test_a_task_ticked_off_without_a_result_comes_back_after_a_week(client, h, db_session):
    e = wait_for(client, h, signed(client, h))
    make_late(db_session, e)
    run(db_session)
    [t] = tasks(db_session, e)
    client.post(f"/tasks/{t.id}/done", json={"outcome": "Phoned the lab"}, headers=h["nurse"])
    now = datetime.now(timezone.utc)
    run(db_session, now + timedelta(days=6))
    assert tasks(db_session, e) == []
    run(db_session, now + timedelta(days=8))
    [t] = tasks(db_session, e)
    client.post(f"/tasks/{t.id}/cancel", json={"outcome": "Never taken"}, headers=h["nurse"])
    run(db_session, now + timedelta(days=30))
    assert tasks(db_session, e) == []


def test_cancelled(client, h, db_session):
    e = wait_for(client, h, signed(client, h))
    make_late(db_session, e)
    run(db_session)
    r = client.post(f"/expected-results/{e['id']}/cancel", headers=h["nurse"])
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert tasks(db_session, e) == []
    run(db_session)
    assert tasks(db_session, e) == []
    match(client, h, e, capture(client, h, LAB), expect=409)
    r = client.get(f"/patients/{h['sarah_id']}/expected-results", headers=h["doc"])
    assert r.json() == []


def test_removing_the_matched_result_waits_again(client, h, db_session):
    e = wait_for(client, h, signed(client, h))
    result = capture(client, h, LAB)
    match(client, h, e, result)
    client.post(f"/results/{result['id']}/remove", json={"reason": "Wrong patient"}, headers=h["nurse"])
    assert status(db_session, e) == "waiting"


def test_who_may_and_double_taps(client, h, db_session):
    c = signed(client, h)
    first, second = wait_for(client, h, c), wait_for(client, h, c)
    assert first["id"] == second["id"]
    for who in ("nurse", "desk", "bill"):
        wait_for(client, h, c, "FBC", who=who, expect=403)
    wait_for(client, h, c, "FBC", days=-1, expect=422)
    assert client.get(f"/patients/{h['sarah_id']}/expected-results", headers=h["desk"]).status_code == 403
    elsewhere = make_practice(db_session, "B")
    make_staff(db_session, elsewhere, "doc@b.test", Role.doctor)
    h["far"] = login(client, "doc@b.test")
    wait_for(client, h, c, who="far", expect=404)
    result = capture(client, h, LAB)
    assert client.get(f"/results/{result['id']}/expected", headers=h["far"]).status_code == 404
    match(client, h, first, result, who="far", expect=404)
    r = client.post(f"/expected-results/{first['id']}/cancel", headers=h["far"])
    assert r.status_code == 404


@pytest.mark.parametrize(
    "status_,days,opens",
    [("issued", 0, True), ("issued", 1, False), ("draft", -3, False), ("seen", -3, False)],
)
def test_referrals_past_their_day(client, h, db_session, status_, days, opens):
    from app.models import Referral

    r = Referral(
        practice_id=h["practice"].id,
        patient_id=h["sarah_id"],
        practitioner_id=h["doc_id"],
        to_name="Dr Heart",
        to_speciality="Cardiology",
        reason="Murmur",
        status=status_,
        issued_at=datetime.now(timezone.utc) - timedelta(days=20),
        follow_up_on=TODAY + timedelta(days=days),
    )
    db_session.add(r)
    db_session.commit()
    run(db_session)
    run(db_session)
    rows = [t for t in client.get("/tasks", headers=h["desk"]).json() if t["related_id"] == r.id]
    assert len(rows) == (1 if opens else 0)
    if opens:
        text = str(rows)
        # Reception phones the patient. Why they were referred stays with the clinicians.
        assert "Cardiology" not in text and "Murmur" not in text and "Dr Heart" not in text
        r.status = "seen"
        db_session.commit()
        run(db_session)
        assert db_session.query(Task).filter_by(dedupe_key=f"referral:{r.id}", status="open").count() == 0
