"""What the scheme told staff about a member, and what that means for the patient's share."""

from datetime import timedelta

import pytest

from app.claims import Estimate, estimate, latest_benefit_check, local_day
from app.models import BenefitCheck, Patient, Role

from .claims_kit import claim_of, make_patient, post, sent, team, visit
from .conftest import login, make_practice, make_staff


@pytest.fixture()
def h(client, db_session, practice):
    return team(client, db_session, practice)


def check(db, patient, **kw):
    b = BenefitCheck(
        **{"practice_id": patient.practice_id, "patient_id": patient.id, "membership_status": "active", **kw}
    )
    db.add(b)
    db.commit()
    return b


def test_a_private_patient_pays_everything(db_session, practice):
    p = make_patient(db_session, practice, medical_aid_scheme=None, medical_aid_number=None)
    assert estimate(db_session, p, 50000) == Estimate(0, 50000, "private")


def test_nothing_is_guessed_before_benefits_are_checked(db_session, practice):
    p = make_patient(db_session, practice)
    assert estimate(db_session, p, 50000) == Estimate(0, None, "not_checked")
    check(db_session, p, membership_status="unknown", covers_cents=40000)
    assert estimate(db_session, p, 50000).basis == "not_checked"
    check(db_session, p)  # active, but the scheme didn't say how much
    assert estimate(db_session, p, 50000).basis == "not_checked"
    check(db_session, p, covers_cents=40000, valid_until=local_day() - timedelta(days=1))
    assert estimate(db_session, p, 50000).basis == "not_checked"  # out of date


@pytest.mark.parametrize("status", ["ended", "suspended"])
def test_an_inactive_member_pays_everything(db_session, practice, status):
    p = make_patient(db_session, practice)
    check(db_session, p, membership_status=status, covers_cents=40000)
    assert estimate(db_session, p, 50000) == Estimate(0, 50000, "inactive")


@pytest.mark.parametrize(
    "covers, copay, aid",
    [
        (40000, None, 40000),
        (50000, 10000, 40000),
        (90000, None, 50000),
        (90000, 5000, 45000),
        (5000, 9000, 0),
        (0, None, 0),
    ],
)
def test_the_split_after_a_check(db_session, practice, covers, copay, aid):
    p = make_patient(db_session, practice)
    check(db_session, p, covers_cents=covers, copay_cents=copay)
    assert estimate(db_session, p, 50000) == Estimate(aid, 50000 - aid, "checked")


def test_the_latest_check_counts(db_session, practice):
    p = make_patient(db_session, practice)
    old = check(db_session, p, covers_cents=1)
    old.checked_at -= timedelta(days=3)
    new = check(db_session, p, covers_cents=2)
    assert latest_benefit_check(db_session, p.id).id == new.id


def test_a_dependant_is_on_the_main_members_scheme(db_session, practice):
    mother = make_patient(db_session, practice)
    child = make_patient(
        db_session, practice, guardian_patient_id=mother.id, medical_aid_scheme=None, medical_aid_number=None
    )
    assert estimate(db_session, child, 50000).basis == "not_checked"
    # What the mother has left isn't what the child has left.
    check(db_session, mother, covers_cents=40000)
    assert estimate(db_session, child, 50000).basis == "not_checked"
    # But when her membership ends, so does the child's.
    check(db_session, mother, membership_status="ended")
    assert estimate(db_session, child, 50000) == Estimate(0, 50000, "inactive")
    check(db_session, child, covers_cents=30000)
    assert estimate(db_session, child, 50000) == Estimate(30000, 20000, "checked")


def test_recording_a_check(client, db_session, practice, h):
    p = make_patient(db_session, practice)
    until = local_day() + timedelta(days=60)
    body = {
        "membership_status": "active",
        "valid_until": until.isoformat(),
        "benefits": "GP visits left: 3",
        "covers_cents": 40000,
        "copay_cents": 5000,
        "checked_via": "Phone",
        "reference": "Call 12",
        "authorisation_required": False,
    }
    out = post(client, h, f"/patients/{p.id}/benefit-checks", body, who="desk", expect=201)
    assert out["checked_by_name"] == "desk@a.test" and out["covers_cents"] == 40000
    db_session.expire_all()
    assert db_session.get(Patient, p.id).medical_aid_valid_until is None  # the card wasn't compared
    # A double tap is the same check.
    assert (
        post(client, h, f"/patients/{p.id}/benefit-checks", body, who="desk", expect=201)["id"] == out["id"]
    )
    post(
        client,
        h,
        f"/patients/{p.id}/benefit-checks",
        {**body, "card_matches": True, "reference": "Call 13"},
        expect=201,
    )
    db_session.expire_all()
    assert db_session.get(Patient, p.id).medical_aid_valid_until == until
    rows = client.get(f"/patients/{p.id}/benefit-checks", headers=h["bill"]).json()
    assert [r["reference"] for r in rows] == ["Call 13", "Call 12"]


def test_a_check_updates_bills_that_are_not_final_yet(client, db_session, practice, h):
    p = make_patient(db_session, practice)
    draft = visit(db_session, practice, p)
    assert client.get(f"/invoices/{draft.id}", headers=h["bill"]).json()["estimate_basis"] == "not_checked"
    assert draft.medical_aid_estimate_cents == 50000  # what will be claimed
    post(
        client,
        h,
        f"/patients/{p.id}/benefit-checks",
        {"membership_status": "active", "covers_cents": 40000},
        expect=201,
    )
    out = client.get(f"/invoices/{draft.id}", headers=h["bill"]).json()
    assert (out["medical_aid_estimate_cents"], out["patient_estimate_cents"]) == (40000, 10000)
    assert out["estimate_basis"] == "checked"


def test_a_check_after_approval_still_counts_until_the_claim_is_sent(client, db_session, practice, h):
    p = make_patient(db_session, practice)
    inv = visit(db_session, practice, p)
    post(client, h, f"/invoices/{inv.id}/approve")
    url = f"/patients/{p.id}/benefit-checks"
    post(client, h, url, {"membership_status": "active", "covers_cents": 40000}, expect=201)
    assert claim_of(client, h, inv)["claimed_cents"] == 40000
    sent(client, h, inv)
    post(client, h, url, {"membership_status": "active", "covers_cents": 10000}, expect=201)
    assert claim_of(client, h, inv)["claimed_cents"] == 40000  # what was really sent


def test_a_full_claim_is_not_called_an_estimate(client, db_session, practice, h):
    p = make_patient(db_session, practice)
    inv = visit(db_session, practice, p)
    sent(client, h, inv)  # before anybody checked
    check(db_session, p, covers_cents=40000)
    assert client.get(f"/invoices/{inv.id}", headers=h["bill"]).json()["estimate_basis"] == "not_checked"


def test_who_may_check_benefits(client, db_session, practice, h):
    p = make_patient(db_session, practice)
    url = f"/patients/{p.id}/benefit-checks"
    for who in ("doc", "nurse"):
        assert client.post(url, json={"membership_status": "active"}, headers=h[who]).status_code == 403
    other = make_practice(db_session, "B")
    make_staff(db_session, other, "bill@b.test", Role.billing_admin)
    b = login(client, "bill@b.test")
    assert client.get(url, headers=b).status_code == 404
    assert client.post(url, json={"membership_status": "active"}, headers=b).status_code == 404
    stranger = visit(db_session, practice, make_patient(db_session, practice, first_name="Else"))
    from app.models import Consultation

    appt = db_session.get(Consultation, stranger.consultation_id).appointment_id
    assert (
        client.post(
            url, json={"membership_status": "active", "appointment_id": appt}, headers=h["desk"]
        ).status_code
        == 404
    )
