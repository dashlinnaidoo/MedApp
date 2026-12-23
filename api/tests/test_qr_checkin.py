"""Checking in by scanning the poster at reception."""

from datetime import datetime, timedelta, timezone

import pytest

from app import qr
from app.models import Appointment, AppointmentStatus, AuditLog
from app.poster import practice_code
from app.services import day_bounds

from .conftest import login, make_practice, make_staff, patient_token
from .test_clinical_billing import setup_team

# --- the picture itself -----------------------------------------------------------


def read_back(grid: list[list[bool]]) -> str:
    """A small QR reader, written from the standard and not from the encoder: it finds the
    mask, walks the modules, checks every error correction block and reads the text."""
    n = len(grid)
    version = (n - 17) // 4
    bits15 = [(8, i) for i in (0, 1, 2, 3, 4, 5, 7, 8)] + [(i, 8) for i in (7, 5, 4, 3, 2, 1, 0)]
    fmt = int("".join("1" if grid[r][c] else "0" for r, c in bits15), 2) ^ 0b101010000010010
    assert fmt >> 13 == 0b00, "error correction level M"
    mask = (fmt >> 10) & 7
    rules = [
        lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
        lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
        lambda r, c: (r * c) % 2 + (r * c) % 3 == 0, lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
        lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0]
    centres = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38],
               8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}[version]

    def fixed(r, c):
        if r == 6 or c == 6 or (r < 9 and c < 9) or (r < 9 and c >= n - 8) or (r >= n - 8 and c < 9):
            return True
        if version >= 7 and ((r < 6 and c >= n - 11) or (c < 6 and r >= n - 11)):
            return True
        corners = {(6, 6), (6, n - 7), (n - 7, 6)}
        return any(abs(r - y) <= 2 and abs(c - x) <= 2 for y in centres for x in centres
                   if (y, x) not in corners)

    bits, up = [], True
    for right in [c for c in range(n - 1, 0, -2) if c > 6] + [5, 3, 1]:
        for r in range(n - 1, -1, -1) if up else range(n):
            for c in (right, right - 1):
                if not fixed(r, c):
                    bits.append(grid[r][c] ^ rules[mask](r, c))
        up = not up
    words = [int("".join("1" if b else "0" for b in bits[i:i + 8]), 2) for i in range(0, len(bits) - 7, 8)]
    # (error words per block, [data words in each block]) for level M.
    ec, sizes = {1: (10, [16]), 2: (16, [28]), 3: (26, [44]), 4: (18, [32] * 2), 5: (24, [43] * 2),
                 6: (16, [27] * 4), 7: (18, [31] * 4), 8: (22, [38] * 2 + [39] * 2),
                 9: (22, [36] * 3 + [37] * 2), 10: (26, [43] * 4 + [44])}[version]
    blocks = [[] for _ in sizes]
    it = iter(words)
    for i in range(max(sizes)):
        for b, size in enumerate(sizes):
            if i < size:
                blocks[b].append(next(it))
    data = [w for b in blocks for w in b]
    for _ in range(ec):
        for b in blocks:
            b.append(next(it))

    def mul(a, b):
        out = 0
        while b:
            out ^= a if b & 1 else 0
            a = (a << 1) ^ (0x11D if a & 0x80 else 0)
            b >>= 1
        return out

    root = 1
    for _ in range(ec):
        for b in blocks:
            value = 0
            for w in b:
                value = mul(value, root) ^ w
            assert value == 0, "a block doesn't match its error correction"
        root = mul(root, 2)
    stream = "".join(f"{w:08b}" for w in data)
    assert stream[:4] == "0100"
    width = 8 if version < 10 else 16
    length = int(stream[4:4 + width], 2)
    body = stream[4 + width:4 + width + length * 8]
    return bytes(int(body[i:i + 8], 2) for i in range(0, len(body), 8)).decode()


@pytest.mark.parametrize("text", [
    "A", "https://www.example.co.za/portal?checkin=ABCDEFGHJKLM", "é" * 20,
    *("https://x.co.za/" + "a" * n for n in (30, 60, 80, 100, 120, 140, 160, 190))])
def test_the_code_reads_back(text):
    assert read_back(qr.encode(text)) == text


def test_text_that_does_not_fit_is_refused():
    with pytest.raises(ValueError):
        qr.encode("a" * 400)


# --- the poster and the check-in ----------------------------------------------------


@pytest.fixture()
def team(client, db_session, practice, monkeypatch):
    h = setup_team(client, db_session, practice)
    me, h["sarah"] = patient_token(client, practice, monkeypatch)
    h["sarah_id"], h["practice_id"] = me["id"], practice.id
    return h


def visit(client, h, hours=0, days=0, patient_id=None, **extra) -> str:
    """Hours after 09:00 today, so the time of day the tests run doesn't matter."""
    at = day_bounds(datetime.now(timezone.utc))[0] + timedelta(hours=9 + hours, days=days)
    r = client.post("/appointments", headers=h["desk"], json={
        "patient_id": patient_id or h["sarah_id"], "starts_at": at.isoformat(), **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def scan(client, h, code=None, who="sarah", **body):
    return client.post("/portal/arrive", headers=h[who],
                       json={"code": code or practice_code(h["practice_id"]), **body})


def test_the_poster_leads_to_this_practice(client, team):
    r = client.get("/checkin-poster", headers=team["desk"])
    assert r.status_code == 200
    body = r.json()
    assert body["url"].endswith(f"/portal?checkin={practice_code(team['practice_id'])}")
    assert body["practice_name"] == "Practice A" and body["path"].startswith("M")
    assert client.get("/checkin-poster", headers=team["bill"]).status_code == 403
    assert client.get("/checkin-poster", headers=team["sarah"]).status_code == 401


def test_a_scan_checks_the_patient_in(client, db_session, team):
    a = visit(client, team)
    r = scan(client, team)
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "checked_in" and r.json()["visits"][0]["appointment_id"] == a
    assert db_session.get(Appointment, a).status == AppointmentStatus.checked_in
    # Scanning again changes nothing.
    arrived = db_session.get(Appointment, a).checked_in_at
    again = scan(client, team)
    assert again.status_code == 200 and again.json()["state"] == "already_here"
    db_session.expire_all()
    assert db_session.get(Appointment, a).checked_in_at == arrived
    assert db_session.query(AuditLog).filter_by(action="check_in").count() == 1


def test_a_wrong_code(client, db_session, team):
    a = visit(client, team)
    other = make_practice(db_session, "B")
    for code in ("NONSENSE", practice_code(other.id)):
        r = scan(client, team, code)
        assert r.status_code == 404 and "isn't for this practice" in r.json()["detail"]
    assert db_session.get(Appointment, a).status == AppointmentStatus.booked
    assert client.post("/portal/arrive", json={"code": practice_code(team["practice_id"])}).status_code == 401


def test_the_wrong_day_and_no_visit(client, db_session, team):
    r = scan(client, team)
    assert r.status_code == 404 and "no visit booked for today" in r.json()["detail"]
    a = visit(client, team, days=2)
    r = scan(client, team)
    assert r.status_code == 404 and "Your next visit is on" in r.json()["detail"]
    assert scan(client, team, appointment_id=a).status_code == 404
    assert db_session.get(Appointment, a).status == AppointmentStatus.booked


def test_two_visits_today_ask_which_one(client, db_session, team):
    first, second = visit(client, team), visit(client, team, hours=4)
    r = scan(client, team)
    assert r.json()["state"] == "choose"
    assert [v["appointment_id"] for v in r.json()["visits"]] == [first, second]
    assert db_session.query(AuditLog).filter_by(action="check_in").count() == 0
    assert scan(client, team, appointment_id=first).json()["state"] == "checked_in"
    # A second scan by accident must not check in the afternoon visit.
    r = scan(client, team)
    assert r.json()["state"] == "choose" and [v["here"] for v in r.json()["visits"]] == [True, False]
    db_session.expire_all()
    assert db_session.get(Appointment, second).status == AppointmentStatus.booked


def test_marked_as_not_arrived_can_still_check_in_and_cancelled_cannot(client, db_session, team):
    late, gone = visit(client, team), visit(client, team, hours=2)
    db_session.get(Appointment, late).status = AppointmentStatus.no_show
    db_session.get(Appointment, gone).status = AppointmentStatus.cancelled
    db_session.commit()
    assert scan(client, team, appointment_id=gone).status_code == 404
    assert scan(client, team).json()["visits"][0]["appointment_id"] == late


def test_a_child_is_checked_in_by_the_parent_and_strangers_are_not(client, db_session, team):
    child = client.post("/patients", headers=team["desk"], json={
        "first_name": "Lily", "last_name": "Example", "date_of_birth": "2018-02-03",
        "guardian_patient_id": team["sarah_id"]}).json()["patient"]["id"]
    stranger = client.post("/patients", headers=team["desk"], json={
        "first_name": "Bob", "last_name": "Other", "date_of_birth": "1970-01-01"}).json()["patient"]["id"]
    theirs = visit(client, team, patient_id=stranger)
    a = visit(client, team, hours=1, patient_id=child)
    assert scan(client, team, appointment_id=theirs).status_code == 404
    assert scan(client, team).json()["visits"][0]["appointment_id"] == a
    make_staff(db_session, make_practice(db_session, "C"), "rec@c.test")
    other = client.get("/checkin-poster", headers=login(client, "rec@c.test")).json()
    assert practice_code(team["practice_id"]) not in other["url"]
