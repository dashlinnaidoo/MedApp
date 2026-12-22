"""What is checked before staff send a claim."""

import pytest

from app.models import BenefitCheck, InvoiceStatus, Practice, StaffUser, Tariff

from .claims_kit import claim_of, make_patient, post, sent, tasks, team, visit


@pytest.fixture()
def h(client, db_session, practice):
    return team(client, db_session, practice)


def problems(client, h, inv, blocking=True):
    return [p["code"] for p in claim_of(client, h, inv)["problems"] if p["blocking"] is blocking]


def blocked(client, h, inv, code):
    """The one problem is reported, and the claim can't be marked as sent, even with a tick."""
    assert problems(client, h, inv) == [code]
    c = claim_of(client, h, inv)
    assert c["status"] == "needs_correction"
    post(client, h, f"/claims/{c['id']}/sent", {"confirm_warnings": True}, expect=422)
    assert claim_of(client, h, inv)["attempt"] == 0


def warned(client, h, inv, code):
    """The warning is shown, and staff can go ahead once they say they've seen it."""
    assert problems(client, h, inv) == [] and problems(client, h, inv, blocking=False) == [code]
    c = claim_of(client, h, inv)
    assert c["status"] == "ready"
    detail = post(client, h, f"/claims/{c['id']}/sent", expect=422)["detail"]
    assert c["problems"][0]["message"] in detail
    assert sent(client, h, inv, confirm_warnings=True)["status"] == "submitted"


def test_a_complete_claim_has_no_problems(client, db_session, practice, h):
    assert claim_of(client, h, visit(db_session, practice))["problems"] == []


@pytest.mark.parametrize(
    "missing, code",
    [
        ({"medical_aid_scheme": None}, "no_scheme"),
        ({"medical_aid_number": None}, "no_member_number"),
        ({"medical_aid_verified_at": None}, "not_verified"),
    ],
)
def test_medical_aid_details(client, db_session, practice, h, missing, code):
    blocked(client, h, visit(db_session, practice, make_patient(db_session, practice, **missing)), code)


def test_no_diagnosis_code(client, db_session, practice, h):
    blocked(client, h, visit(db_session, practice, diagnoses=()), "no_icd10")


def test_unknown_diagnosis_code(client, db_session, practice, h):
    blocked(client, h, visit(db_session, practice, diagnoses=("I10", "QQ9")), "unknown_icd10")


def test_no_lines(client, db_session, practice, h):
    blocked(client, h, visit(db_session, practice, codes=()), "no_lines")


def test_line_without_a_price(client, db_session, practice, h):
    blocked(client, h, visit(db_session, practice, codes=("0190", "9999")), "zero_price")


def test_dependant_without_a_code(client, db_session, practice, h):
    mother = make_patient(db_session, practice)
    child = make_patient(
        db_session,
        practice,
        first_name="Lily",
        guardian_patient_id=mother.id,
        medical_aid_scheme=None,
        medical_aid_number=None,
        dependant_code=None,
        medical_aid_verified_at=None,
    )
    inv = visit(db_session, practice, child)
    blocked(client, h, inv, "no_dependant_code")
    assert claim_of(client, h, inv)["member_number"] == "B100"  # the main member's
    child.dependant_code = "02"
    db_session.commit()
    assert claim_of(client, h, inv)["status"] == "ready"


def test_practice_number(client, db_session, practice, h):
    inv = visit(db_session, practice)
    db_session.get(Practice, practice.id).bhf_practice_number = None
    db_session.commit()
    blocked(client, h, inv, "no_practice_number")


def test_doctor_without_a_registration_number(client, db_session, practice, h):
    inv = visit(db_session, practice)
    db_session.query(StaffUser).filter_by(email="doc@a.test").one().hpcsa_number = " "
    db_session.commit()
    blocked(client, h, inv, "no_hpcsa_number")


def test_possible_duplicate(client, db_session, practice, h):
    p = make_patient(db_session, practice)
    db_session.add(Tariff(practice_id=practice.id, code="0308", description="Injection", amount_cents=12000))
    db_session.commit()
    first = visit(db_session, practice, p)
    visit(db_session, practice, p, codes=("0308",))  # the same day, but other work
    visit(db_session, practice, p, days_ago=1)  # the same work, but another day
    assert problems(client, h, first, blocking=False) == []
    second = visit(db_session, practice, p)
    warned(client, h, second, "duplicate")
    second.status = InvoiceStatus.void
    db_session.commit()
    assert problems(client, h, first, blocking=False) == []


def test_price_that_differs_from_the_price_list(client, db_session, practice, h):
    inv = visit(db_session, practice)
    db_session.query(Tariff).one().amount_cents = 51000
    db_session.commit()
    warned(client, h, inv, "price_differs")


def test_past_the_four_month_deadline(client, db_session, practice, h):
    warned(client, h, visit(db_session, practice, days_ago=130), "past_deadline")


@pytest.mark.parametrize("status", ["ended", "suspended"])
def test_membership_not_active(client, db_session, practice, h, status):
    inv = visit(db_session, practice)
    db_session.add(BenefitCheck(practice_id=practice.id, patient_id=inv.patient_id, membership_status=status))
    db_session.commit()
    warned(client, h, inv, "membership")


def test_authorisation_number(client, db_session, practice, h):
    inv = visit(db_session, practice)
    b = BenefitCheck(
        practice_id=practice.id,
        patient_id=inv.patient_id,
        membership_status="active",
        authorisation_required=True,
    )
    db_session.add(b)
    db_session.commit()
    warned(client, h, inv, "authorisation")


def test_a_claim_that_needs_correcting_opens_a_task_until_it_is_right(client, db_session, practice, h):
    p = make_patient(db_session, practice, medical_aid_verified_at=None)
    inv = visit(db_session, practice, p, days_ago=1)
    c = claim_of(client, h, inv)
    (t,) = tasks(db_session, f"claim_fix:{c['id']}")
    assert t.assigned_role == "billing_admin" and t.link == f"/claims?claim={c['id']}"
    post(client, h, f"/patients/{p.id}/medical-aid/verify", {"verified": True})
    assert claim_of(client, h, inv)["status"] == "ready"
    assert tasks(db_session, f"claim_fix:{c['id']}") == []


def test_no_task_while_reception_is_still_busy_with_the_visit(client, db_session, practice, h):
    c = claim_of(client, h, visit(db_session, practice, codes=()))
    assert c["status"] == "needs_correction" and tasks(db_session, f"claim_fix:{c['id']}") == []


def test_a_task_somebody_said_is_not_needed_stays_away(client, db_session, practice, h):
    inv = visit(
        db_session, practice, make_patient(db_session, practice, medical_aid_verified_at=None), days_ago=1
    )
    c = claim_of(client, h, inv)
    (t,) = tasks(db_session, f"claim_fix:{c['id']}")
    post(client, h, f"/tasks/{t.id}/cancel", {"outcome": "Patient is leaving the scheme"})
    claim_of(client, h, inv)
    assert tasks(db_session, f"claim_fix:{c['id']}") == []
