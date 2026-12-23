"""Follow-ups that reach reception, and referral letters."""

import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.follow_up import due_date
from app.models import AuditLog, Consultation, Referral, Role, Task
from app.scheduling import local_day
from app.services import day_bounds

from .conftest import login, make_practice, make_staff
from .test_clinical_billing import booked_patient, setup_team

SIGNED = date(2026, 1, 31)
TODAY = local_day(datetime.now(timezone.utc))
WHEN = {
    "None needed": None, "Only if not better": None, "When results are back": None,
    "In 2 days": date(2026, 2, 2), "In 1 week": date(2026, 2, 7), "In 2 weeks": date(2026, 2, 14),
    "In 1 month": date(2026, 2, 28), "In 3 months": date(2026, 4, 30), "In 6 months": date(2026, 7, 31),
}


def options(path: str) -> list[str]:
    text = (Path(__file__).parents[2] / path).read_text()
    return re.findall(r'"([^"]+)"', re.search(r"FOLLOW_UPS = \[(.*?)\]", text, re.S)[1])


@pytest.mark.parametrize("path", ["web/lib/options.ts", "mobile/src/options.ts"])
def test_every_option_on_the_screens_is_understood(path):
    for option in options(path):
        assert option in WHEN, f"Decide what {option!r} means in app/follow_up.py"
        assert due_date(option, SIGNED) == WHEN[option]


@pytest.mark.parametrize("text, due", [
    ("in 10 days ", date(2026, 2, 10)), ("3 months", date(2026, 4, 30)), ("", None),
    ("In 2 weeks with new bloods", None), ("Rest 2 days, then phone", None), ("In 999 years", None)])
def test_free_text_only_counts_when_it_is_clearly_a_date(text, due):
    assert due_date(text, SIGNED) == due


@pytest.fixture()
def team(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    h["pid"], appt = booked_patient(client, h)
    h["c"] = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=h["doc"]).json()
    return h


def edit(client, h, **fields):
    r = client.patch(f"/consultations/{h['c']['id']}", json=fields, headers=h["doc"])
    assert r.status_code == 200, r.text


def sign(client, h, follow_up):
    edit(client, h, follow_up=follow_up, bill_to="private")
    assert client.post(f"/consultations/{h['c']['id']}/sign", headers=h["doc"]).status_code == 200


def tasks(db, h, *status):
    db.expire_all()
    q = db.query(Task).filter_by(dedupe_key=f"follow_up:{h['c']['id']}")
    return [t for t in q if t.status in (status or ("open",))]


def test_signing_gives_reception_a_follow_up_to_book(client, db_session, team):
    sign(client, team, "In 2 weeks")
    [t] = tasks(db_session, team)
    due = TODAY + timedelta(days=14)
    assert db_session.get(Consultation, team["c"]["id"]).follow_up_due == due
    assert (t.kind, t.assigned_role, t.patient_id) == ("book_follow_up", "receptionist", team["pid"])
    assert local_day(t.due_at) == due and "In 2 weeks" in t.detail
    assert t.link == f"/book?patient={team['pid']}&type=Follow-up"
    assert t.id in [x["id"] for x in client.get("/tasks", headers=team["desk"]).json()]


def test_free_text_goes_to_reception_as_written(client, db_session, team):
    sign(client, team, "In 2 weeks with new bloods")
    [t] = tasks(db_session, team)
    assert t.detail == "In 2 weeks with new bloods" and t.due_at is None


@pytest.mark.parametrize("text", ["None needed", "Only if not better", "", "  "])
def test_nothing_to_book_makes_no_task(client, db_session, team, text):
    sign(client, team, text)
    assert tasks(db_session, team) == []


def test_amending_does_not_repeat_the_task(client, db_session, team):
    sign(client, team, "In 1 week")
    [t] = tasks(db_session, team)
    edit(client, team, notes="Spelling", amendment_reason="Typo")
    edit(client, team, follow_up="In 1 week", amendment_reason="Same again")
    assert [x.id for x in tasks(db_session, team)] == [t.id]
    client.post(f"/tasks/{t.id}/done", json={"outcome": "Booked"}, headers=team["desk"])
    edit(client, team, notes="More", follow_up="In 1 week", amendment_reason="Typo")
    assert tasks(db_session, team) == []
    # A different follow-up is new work, and "none needed" takes it away.
    edit(client, team, follow_up="When results are back", amendment_reason="Bloods taken")
    [new] = tasks(db_session, team)
    assert new.due_at is None and new.id != t.id
    edit(client, team, follow_up="None needed", amendment_reason="Not needed")
    assert tasks(db_session, team) == []
    assert db_session.get(Consultation, team["c"]["id"]).follow_up_due is None


def book_follow_up(client, h, type_="Follow-up", days=7):
    at = day_bounds(datetime.now(timezone.utc))[0] + timedelta(days=days, hours=10)
    r = client.post("/appointments", headers=h["desk"], json={
        "patient_id": h["pid"], "starts_at": at.isoformat(), "consultation_type": type_})
    assert r.status_code == 201, r.text


def test_booking_the_follow_up_finishes_the_task(client, db_session, team):
    sign(client, team, "In 1 week")
    book_follow_up(client, team, "Vaccination", 3)
    assert len(tasks(db_session, team)) == 1
    book_follow_up(client, team)
    assert tasks(db_session, team) == [] and len(tasks(db_session, team, "done")) == 1


def test_a_follow_up_booked_before_signing_needs_no_task(client, db_session, team):
    book_follow_up(client, team)
    sign(client, team, "In 1 week")
    assert tasks(db_session, team) == []
    assert db_session.get(Consultation, team["c"]["id"]).follow_up_due == TODAY + timedelta(days=7)


# --- referral letters ---------------------------------------------------------------


def refer(client, h, who="doc", **body):
    return client.post(f"/consultations/{h['c']['id']}/referrals", headers=h[who], json={
        "to_name": "Dr Mokoena", "to_speciality": "Cardiologist", "reason": "Chest pain when walking",
        **body})


def test_a_letter_starts_from_the_visit(client, db_session, team):
    edit(client, team, symptoms="Tight chest for a week", vitals={"bp_systolic": 150, "bp_diastolic": 95},
         diagnoses=[{"code": "I10"}], prescriptions=[{"medicine": "Amlodipine 5mg", "dose": "1 tablet"}],
         notes="Patient is worried about money")
    r = refer(client, team)
    assert r.status_code == 201, r.text
    body = r.json()
    letter = body["letter"]
    for words in ("Dear Dr Mokoena", "Joseph Sample", "Chest pain when walking", "Tight chest for a week",
                  "150/95", "(I10)", "Amlodipine 5mg", "Allergies: none recorded"):
        assert words in letter, words
    assert "money" not in letter  # the doctor's private notes stay private
    assert (body["status"], body["issued_at"], body["follow_up_on"]) == ("draft", None, None)
    assert body["practitioner_hpcsa_number"] == "MP0000001"
    listed = client.get(f"/consultations/{team['c']['id']}/referrals", headers=team["nurse"]).json()
    assert [x["id"] for x in listed] == [body["id"]]


def test_a_double_tap_makes_one_letter(client, db_session, team):
    a, b = (refer(client, team, request_id="6c1cf0d6-7c0a-4b63-9f0b-2f7d7d1f0a11").json() for _ in range(2))
    assert a["id"] == b["id"] and db_session.query(Referral).count() == 1


def test_edit_issue_and_then_leave_it_alone(client, db_session, team):
    rid = refer(client, team).json()["id"]
    r = client.patch(f"/referrals/{rid}", json={"letter": "Dear colleague"}, headers=team["doc"])
    assert r.json()["letter"] == "Dear colleague"
    assert client.post(f"/referrals/{rid}/issue", json={"follow_up_on": "2020-01-01"},
                       headers=team["doc"]).status_code == 422
    soon = (TODAY + timedelta(days=10)).isoformat()
    r = client.post(f"/referrals/{rid}/issue", json={"follow_up_on": soon}, headers=team["doc"])
    assert (r.json()["status"], r.json()["follow_up_on"]) == ("issued", soon) and r.json()["issued_at"]
    # Again, by a double tap: nothing changes.
    again = client.post(f"/referrals/{rid}/issue", json={}, headers=team["doc"]).json()
    assert (again["issued_at"], again["follow_up_on"]) == (r.json()["issued_at"], soon)
    assert db_session.query(AuditLog).filter_by(entity="referral", action="issue").count() == 1
    assert client.patch(f"/referrals/{rid}", json={"letter": "x"}, headers=team["doc"]).status_code == 409
    assert client.delete(f"/referrals/{rid}", headers=team["doc"]).status_code == 409


def test_a_letter_is_chased_after_four_weeks_unless_told_otherwise(client, team):
    rid = refer(client, team).json()["id"]
    r = client.post(f"/referrals/{rid}/issue", json={}, headers=team["doc"]).json()
    assert r["follow_up_on"] == (TODAY + timedelta(days=28)).isoformat()


def test_an_empty_letter_is_not_issued_and_a_draft_can_be_thrown_away(client, db_session, team):
    rid = refer(client, team).json()["id"]
    client.patch(f"/referrals/{rid}", json={"letter": "  "}, headers=team["doc"])
    assert client.post(f"/referrals/{rid}/issue", json={}, headers=team["doc"]).status_code == 422
    assert client.delete(f"/referrals/{rid}", headers=team["doc"]).status_code == 204
    assert db_session.query(Referral).count() == 0


def test_who_may_write_and_read_letters(client, db_session, team):
    rid = refer(client, team).json()["id"]
    assert refer(client, team, "nurse").status_code == 403 and refer(client, team, "desk").status_code == 403
    assert client.get(f"/referrals/{rid}", headers=team["nurse"]).status_code == 200
    assert client.get(f"/referrals/{rid}", headers=team["desk"]).status_code == 403
    make_staff(db_session, make_practice(db_session, "B"), "doc@b.test", Role.doctor)
    team["other"] = login(client, "doc@b.test")
    assert client.get(f"/referrals/{rid}", headers=team["other"]).status_code == 404
    assert client.post(f"/referrals/{rid}/issue", json={}, headers=team["other"]).status_code == 404
    assert refer(client, team, "other").status_code == 404
