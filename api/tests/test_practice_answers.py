"""The manager fills in what the automatic reply may tell patients."""

from sqlalchemy import select

from app.models import Practice, Tariff

from .conftest import make_practice
from .test_clinical_billing import setup_team
from .test_conversations import sarah, write  # noqa: F401  (fixture)

FORM = {
    "opening_hours": " Weekdays 08:00 to 17:00 ",
    "directions": "Next to the library.",
    "emergency_note": "After hours: 012 000 0000",
    "prices": [],
}


def test_the_manager_fills_them_in_and_patients_get_them(client, db_session, practice, sarah):  # noqa: F811
    team = setup_team(client, db_session, practice)
    other = make_practice(db_session, "B")
    db_session.add(Tariff(practice_id=practice.id, code="0308", description="Injection", amount_cents=12000))
    db_session.add(Tariff(practice_id=other.id, code="9", description="Theirs", amount_cents=1))
    db_session.commit()
    now = client.get("/practice/answers", headers=team["mgr"]).json()
    assert now["opening_hours"] is None
    assert [(p["description"], p["shown"]) for p in now["prices"]] == [
        ("GP consultation", False),
        ("Injection", False),
    ]

    r = client.put("/practice/answers", json={**FORM, "prices": ["0190"]}, headers=team["mgr"])
    assert r.status_code == 200 and r.json()["opening_hours"] == "Weekdays 08:00 to 17:00"
    assert [p["code"] for p in r.json()["prices"] if p["shown"]] == ["0190"]
    _, h = sarah
    assert "Weekdays 08:00" in write(client, h, choice="hours", body="Opening hours")["messages"][-1]["body"]
    prices = write(client, h, choice="fees", body="Prices")["messages"][-1]["body"]
    assert "GP consultation: R 500.00" in prices and "Injection" not in prices
    assert "012 000 0000" in write(client, h, body="chest pain")["messages"][-1]["body"]

    # Emptied again: a person answers. Another practice's prices are not ours to show.
    r = client.put("/practice/answers", json={**FORM, "opening_hours": " "}, headers=team["mgr"])
    assert r.json()["opening_hours"] is None and not any(p["shown"] for p in r.json()["prices"])
    assert (
        client.put("/practice/answers", json={**FORM, "prices": ["9"]}, headers=team["mgr"]).status_code
        == 422
    )
    db_session.expire_all()
    assert db_session.get(Practice, other.id).directions is None
    assert not db_session.scalar(select(Tariff.show_to_patients).where(Tariff.practice_id == other.id))
    long = client.put("/practice/answers", json={**FORM, "directions": "x" * 1001}, headers=team["mgr"])
    assert long.status_code == 422
    for who in ("doc", "nurse", "bill", "desk"):
        assert client.get("/practice/answers", headers=team[who]).status_code == 403
        assert client.put("/practice/answers", json=FORM, headers=team[who]).status_code == 403


def test_saving_the_printed_details_keeps_them(client, db_session, practice):
    team = setup_team(client, db_session, practice)
    client.put("/practice/answers", json=FORM, headers=team["mgr"])
    client.put("/practice", json={"name": "New name"}, headers=team["mgr"])
    assert client.get("/practice/answers", headers=team["mgr"]).json()["directions"] == "Next to the library."
