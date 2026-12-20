"""Times are stored in UTC and always sent with their time zone, so every
screen shows the time the patient booked, whatever the database or computer."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .test_clinical_billing import setup_team


def test_a_booking_keeps_its_time(client, db_session, practice):
    h = setup_team(client, db_session, practice)
    pid = client.post("/patients", json={"first_name": "T", "last_name": "Z", "date_of_birth": "1990-01-01"},
                      headers=h["desk"]).json()["patient"]["id"]
    day = (datetime.now(ZoneInfo("Africa/Johannesburg")) + timedelta(days=2)).date()
    local = datetime(day.year, day.month, day.day, 8, 45, tzinfo=ZoneInfo("Africa/Johannesburg"))
    appt = client.post("/appointments", json={"patient_id": pid, "starts_at": local.isoformat()},
                       headers=h["desk"]).json()
    got = datetime.fromisoformat(appt["starts_at"].replace("Z", "+00:00"))
    assert got.tzinfo is not None, appt["starts_at"]
    assert got == local
    listed = client.get(f"/appointments/by-patient/{pid}", headers=h["desk"]).json()[0]["starts_at"]
    again = datetime.fromisoformat(listed.replace("Z", "+00:00"))
    assert again.tzinfo is not None and again == local
    assert again.astimezone(timezone.utc).hour == 6
