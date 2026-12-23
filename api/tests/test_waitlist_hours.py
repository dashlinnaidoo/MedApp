# ruff: noqa: F811
"""A time that opens at night is offered in the morning, not at two o'clock."""

from datetime import timedelta

import pytest

from app import waitlist
from app.models import OpenedTime, OutboundMessage, WaitlistOffer
from app.sending import MESSAGES, OFFERS, within

from .test_booking import DAY, at, book, team  # noqa: F401
from .test_waitlist import person, status, waits

pytestmark = pytest.mark.sending_hours
NIGHT = DAY - timedelta(days=1)


@pytest.mark.parametrize(
    "hh,mm,offers,messages",
    [
        (6, 59, False, False),
        (7, 0, True, False),
        (8, 0, True, True),
        (17, 59, True, True),
        (18, 0, True, False),
        (19, 59, True, False),
        (20, 0, False, False),
        (0, 30, False, False),
    ],
)
def test_hours_are_the_practices_own(hh, mm, offers, messages):
    assert within(at(hh, mm), *OFFERS) is offers
    assert within(at(hh, mm), *MESSAGES) is messages


def offers(db):
    db.expire_all()
    return db.query(WaitlistOffer).all()


def test_a_time_that_opens_at_night_waits_for_morning(db_session, team):
    entry = waits(db_session, team, person(db_session, team, "A", mobile="+27820000011"))
    for _ in range(2):  # the same time twice is kept once
        assert waitlist.offer_slot(db_session, team["doc_id"], at(8, 30), 15, now=at(22, 0, NIGHT)) is None
        db_session.commit()
    assert db_session.query(OpenedTime).count() == 1
    waitlist.run(db_session, at(6, 59))
    assert offers(db_session) == []
    opened = db_session.query(OutboundMessage).filter_by(title="A time has opened")
    assert opened.count() == 0

    waitlist.run(db_session, at(7, 1))
    [o] = offers(db_session)
    assert o.entry_id == entry.id and o.starts_at == at(8, 30) and o.expires_at == at(7, 31)
    assert db_session.query(OpenedTime).count() == 0
    waitlist.run(db_session, at(7, 2))
    assert len(offers(db_session)) == 1


def test_too_close_by_morning(db_session, team):
    waits(db_session, team, person(db_session, team, "A"))
    waitlist.offer_slot(db_session, team["doc_id"], at(8), 15, now=at(22, 0, NIGHT))
    db_session.commit()
    waitlist.run(db_session, at(7, 1))  # 59 minutes ahead
    assert offers(db_session) == [] and db_session.query(OpenedTime).count() == 0


def test_taken_during_the_night(client, db_session, team):
    waits(db_session, team, person(db_session, team, "A"))
    waitlist.offer_slot(db_session, team["doc_id"], at(8, 30), 15, now=at(22, 0, NIGHT))
    db_session.commit()
    assert book(client, team, at(8, 30)).status_code == 201
    waitlist.run(db_session, at(7, 1))
    assert offers(db_session) == []


def test_not_to_the_patient_who_gave_it_up(db_session, team):
    a = person(db_session, team, "A")
    waits(db_session, team, a)
    waitlist.offer_slot(db_session, team["doc_id"], at(8, 30), 15, now=at(22, 0, NIGHT), not_to=a.id)
    db_session.commit()
    waitlist.run(db_session, at(7, 1))
    assert offers(db_session) == []


def test_an_evening_offer_nobody_answered_goes_on_in_the_morning(db_session, team):
    a = waits(db_session, team, person(db_session, team, "A"), created_at=at(8, 0, NIGHT))
    b = waits(db_session, team, person(db_session, team, "B"), created_at=at(9, 0, NIGHT))
    assert waitlist.offer_slot(db_session, team["doc_id"], at(8, 30), 15, now=at(19, 50, NIGHT))
    db_session.commit()
    waitlist.run(db_session, at(20, 21, NIGHT))
    assert (status(db_session, a), status(db_session, b)) == ("waiting", "waiting")
    waitlist.run(db_session, at(7, 0))
    assert (status(db_session, a), status(db_session, b)) == ("waiting", "offered")
