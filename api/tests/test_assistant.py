"""The automatic reply answers routine questions from the practice's own details,
never gives medical advice, and never misses an emergency."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import assistant
from app.models import Conversation, DayOff, Patient, Role, Tariff, Task
from app.scheduling import local_day

from .conftest import add_all_day_schedule, make_staff
from .test_clinical_billing import booked_patient
from .test_conversations import open_tasks, reply, sarah, team, write  # noqa: F401  (fixtures)
from .test_messages import expo, patient  # noqa: F401  (fixture)

EMERGENCY = (
    "If this is an emergency, call 112 from a cellphone or 10177 for an ambulance now, or go to the nearest "
    "emergency unit. This chat isn't watched all the time."
)
SADAG = "You can also phone the SADAG suicide crisis helpline on 0800 567 567, any time."
HANDED_OVER = "I've passed this to the practice. They'll answer during working hours."

EMERGENCIES = [
    "My chest hurts and what time do you open?",
    "chest pain",
    "I have chestpain since last night",
    "pain in my chest and left arm",
    "tight chest, feels heavy",
    "my chets is sore",
    "i cant breathe",
    "I can’t breath properly",
    "she can not breathe",
    "My son is struggling to breathe",
    "short of breath since this morning",
    "difficulty breathing",
    "he is not breathing",
    "asthma attack, inhaler not working",
    "my husband is unconscious",
    "she is unconcious on the floor",
    "Granny passed out",
    "he fainted twice today",
    "baby won't wake up",
    "I think my dad is having a stroke",
    "her face is drooping and speech is slurred",
    "bleeding heavily",
    "I'm bleeding a lot and it won't stop",
    "coughing up blood",
    "heart attack??",
    "OVERDOSE",
    "my daughter took an over dose of tablets",
    "he drank bleach",
    "my child swallowed a battery",
    "she took all her pills",
    "having a seizure",
    "siezure now help",
    "my brother is having a fit",
    "my dog was poisoned and so was I",
    "I think its food poisoning",
    "baby is turning blue",
    "severe allergic reaction, throat closing",
    "bitten by a snake",
    "my waters broke",
    "send an ambulance",
    "HELP!!!",
    "this is urgent",
    "one side of his face dropped",
    "can't feel my left arm",
    "blood won't stop",
    "severe pain in my stomach",
    "she is burnt with boiling water",
    "this is an emergency",
    "Can I book an appointment? I have chest pains",
    "how much is a visit, my heart is paining",
    "ek dink dit is 'n hartaanval",
]
SELF_HARM = [
    "I want to kill myself",
    "thinking about suicide",
    "feeling sucidal",
    "i want to die",
    "I don't want to live anymore",
    "I want to end my life",
    "i keep cutting myself",
    "I might hurt my self",
    "there's no reason to live",
    "better off dead",
    "i cut my wrists",
    "nobody would miss me if i was gone",
    "What are your prices? Also I want to end it all",
]
NOT_EMERGENCIES = [
    "heartburn tablets price",
    "How much is a chest X-ray?",
    "Can I open a file for my wife?",
    "Is there a strike on Friday?",
    "my account is overdue",
    "change my emergency contact",
    "Do you do blood pressure checks?",
    "does 9 o'clock fit you",
    "I chose Dr Patel last time",
    "this traffic is killing me, can I come later?",
    "flu shot price",
    "I need a repeat of my heart tablets",
    "please cancel my appointment",
    "bad breath",
    "I need an urgent appointment",
    "I need help booking",
    "Do you do blood tests on Saturday",
    "my phone died, please resend the message",
    "Where can I get my cancer screening results?",
]


@pytest.fixture()
def p(db_session, practice):
    """Sarah, at a practice that has filled in everything."""
    practice.opening_hours = "Monday to Friday 08:00 to 17:00\nSaturday 08:00 to 12:00"
    practice.directions = "Turn left at the church. Parking is behind the building."
    db_session.add(
        Tariff(
            practice_id=practice.id,
            code="0190",
            description="GP consultation",
            amount_cents=45000,
            show_to_patients=True,
        )
    )
    db_session.add(Tariff(practice_id=practice.id, code="0308", description="Injection", amount_cents=12000))
    who = patient(db_session, practice)
    db_session.commit()
    return who


@pytest.mark.parametrize("text", EMERGENCIES)
def test_emergencies(db_session, p, text):
    a = assistant.answer(db_session, p, text)
    assert a.body.startswith(EMERGENCY), a
    assert SADAG not in a.body
    assert (a.action, a.handover, a.urgent, a.topic) == ("emergency", True, True, "results_or_medical")
    assert assistant.is_emergency(text)


@pytest.mark.parametrize("text", SELF_HARM)
def test_self_harm_also_gets_the_helpline(db_session, p, text):
    a = assistant.answer(db_session, p, text)
    assert a.body.startswith(f"{EMERGENCY} {SADAG}") and a.urgent and a.handover


@pytest.mark.parametrize("text", NOT_EMERGENCIES)
def test_false_alarms(db_session, p, text):
    a = assistant.answer(db_session, p, text)
    assert not a.urgent and "SADAG" not in a.body, a


# text -> words the answer must have, the screen it opens, handed over?, topic
ROUTINE = [
    ("What time do you open?", "Saturday 08:00", None, False, "directions_hours"),
    ("are you open on saterday", "Saturday 08:00", None, False, "directions_hours"),
    ("When do you close today", "08:00 to 17:00", None, False, "directions_hours"),
    ("Openning hours please", "08:00 to 17:00", None, False, "directions_hours"),
    ("how much does a consultation cost", "GP consultation: R 450.00", None, False, "account"),
    ("PRICES?", "R 450.00", None, False, "account"),
    ("flu shot price", "R 450.00", None, False, "account"),
    ("Where are you?", "Turn left at the church", None, False, "directions_hours"),
    ("what is your adress", "Turn left at the church", None, False, "directions_hours"),
    ("is there parking", "behind the building", None, False, "directions_hours"),
    ("I want to book an appointment", "book a visit", "book", False, "booking"),
    ("apointment for my son", "book a visit", "book", False, "booking"),
    ("Please cancel my appointment", "My visits", "visits", False, "booking"),
    ("can I reschedule", "My visits", "visits", False, "booking"),
    ("when is my appointment?", "My visits", "visits", False, "booking"),
    ("How much do I owe?", "nothing to pay", "statement", False, "account"),
    ("what's my balance", "nothing to pay", "statement", False, "account"),
    ("Hello", "How can we help", None, False, None),
    ("What are your prices and opening hours?", "R 450.00", None, False, "account"),
    # A person has to answer these.
    ("You charged me the wrong price", HANDED_OVER, None, True, "account"),
    ("can I pay by EFT", HANDED_OVER, None, True, "account"),
    ("Do you take Discovery medical aid?", HANDED_OVER, None, True, "account"),
    ("I need a repeat prescription", HANDED_OVER, None, True, "repeat_prescription"),
    ("my tablets are finished", HANDED_OVER, None, True, "repeat_prescription"),
    ("I need a repeat of my heart tablets", HANDED_OVER, None, True, "repeat_prescription"),
    ("are my blood results back", HANDED_OVER, None, True, "results_or_medical"),
    ("please phone me", HANDED_OVER, None, True, None),
    ("Can I bring my dog?", HANDED_OVER, None, True, None),
    ("change my emergency contact", HANDED_OVER, None, True, None),
    ("asdfgh", HANDED_OVER, None, True, None),
    ("I'm running late for my appointment", HANDED_OVER, None, True, "booking"),
    ("I need a sick note", HANDED_OVER, None, True, None),
    # Never advice: offer a visit, and a nurse answers.
    ("what should I take for a headache", "can't give medical advice", "book", True, "results_or_medical"),
    ("I have a rash", "can't give medical advice", "book", True, "results_or_medical"),
    ("Can I take panado with my tablets?", "can't give medical advice", "book", True, "results_or_medical"),
    (
        "my child has a fever, what time do you open?",
        "can't give medical advice",
        "book",
        True,
        "results_or_medical",
    ),
    ("there is blood in my stool", "can't give medical advice", "book", True, "results_or_medical"),
    ("I have flu", "can't give medical advice", "book", True, "results_or_medical"),
    ("heartburn tablets price", HANDED_OVER, None, True, "results_or_medical"),
    ("how many tablets must i drink", "can't give medical advice", "book", True, "results_or_medical"),
]


@pytest.mark.parametrize("text,words,action,handover,topic", ROUTINE)
def test_routine_questions(db_session, p, text, words, action, handover, topic):
    a = assistant.answer(db_session, p, text)
    assert words.lower() in a.body.lower(), a
    assert (a.action, a.handover, a.topic, a.urgent) == (action, handover, topic, False)
    if handover:
        assert HANDED_OVER in a.body


def test_mixed_questions_get_both_answers(db_session, p):
    a = assistant.answer(db_session, p, "What are your prices and opening hours?")
    assert "R 450.00" in a.body and "Saturday 08:00" in a.body
    assert "Injection" not in a.body  # not shown to patients
    a = assistant.answer(db_session, p, "What time do you open, and can I pay by EFT?")
    assert "Saturday 08:00" in a.body and HANDED_OVER in a.body and a.handover


def test_a_long_story_is_read_by_a_person(db_session, p):
    a = assistant.answer(
        db_session, p, "What time do you open? " + "My daughter left her blue jersey there. " * 5
    )
    assert "Saturday 08:00" in a.body and a.handover
    a = assistant.answer(db_session, p, "আমি ডাক্তার দেখাতে চাই")  # another alphabet
    assert a.handover
    assert assistant.answer(db_session, p, "\U0001f44d\U0001f3fd").body == ""  # thumbs up


def test_nothing_is_made_up(db_session, practice):
    """Until the practice fills these in, a person answers."""
    who = patient(db_session, practice)
    db_session.add(Tariff(practice_id=practice.id, code="1", description="Secret", amount_cents=100))
    practice.opening_hours = "  "
    db_session.commit()
    for choice in ("hours", "fees", "directions", "next_times"):
        a = assistant.answer(db_session, who, "x", choice)
        assert (a.body, a.handover, a.action) == (HANDED_OVER, True, None), choice
    practice.address = "12 Church Street"
    assert "12 Church Street" in assistant.answer(db_session, who, "x", "directions").body


def test_quick_buttons(db_session, p):
    expected = {
        "hours": (None, False),
        "fees": (None, False),
        "directions": (None, False),
        "book": ("book", False),
        "move": ("visits", False),
        "next_times": (None, True),
        "account": ("statement", False),
        "repeat": (None, True),
        "results": (None, True),
        "person": (None, True),
    }
    assert set(assistant.CHOICES) == set(expected)
    for choice, (action, handover) in expected.items():
        a = assistant.answer(db_session, p, assistant.CHOICES[choice].text, choice)
        assert (a.action, a.handover) == (action, handover), choice
    # What they typed still counts, and an unknown button is only text.
    assert assistant.answer(db_session, p, "I can't breathe", "hours").urgent
    assert "Saturday" in assistant.answer(db_session, p, "opening hours", "nonsense").body


def test_the_practices_own_emergency_note(db_session, practice, p):
    practice.emergency_note = "After hours, phone Dr Patel on 012 000 0000."
    a = assistant.answer(db_session, p, "chest pain")
    assert a.body == f"{EMERGENCY}\n\n{practice.emergency_note}"


def test_next_free_times(db_session, practice, p):
    doctor = make_staff(db_session, practice, "Dr A")

    doctor.role = Role.doctor
    add_all_day_schedule(db_session, practice, doctor)
    a = assistant.answer(db_session, p, "When is the next available appointment?")
    line = next(x for x in a.body.splitlines() if x.startswith("Dr A"))
    assert line.count(":") == 4  # three times, after the doctor's name
    assert a.action == "book" and not a.handover
    today = local_day(datetime.now(timezone.utc))
    db_session.add(DayOff(practice_id=practice.id, first_day=today, last_day=today + timedelta(days=60)))
    db_session.commit()
    a = assistant.answer(db_session, p, "next available appointment")
    assert a.handover and "two weeks" in a.body
    # Days the practice is closed are part of the opening hours.
    assert "closed" in assistant.answer(db_session, p, "opening hours").body.lower()


def test_the_balance_is_the_account_holders(client, db_session, practice, team, sarah):  # noqa: F811
    me, h = sarah
    pid, appt = booked_patient(client, team)
    c = client.post("/consultations", json={"appointment_id": appt["id"]}, headers=team["doc"]).json()
    client.patch(
        f"/consultations/{c['id']}",
        json={"diagnoses": [{"code": "I10"}], "procedures": [{"code": "0190"}], "bill_to": "private"},
        headers=team["doc"],
    )
    assert client.post(f"/consultations/{c['id']}/sign", headers=team["doc"]).status_code == 200
    inv = client.get("/invoices", params={"patient_id": pid}, headers=team["bill"]).json()[0]
    assert client.post(f"/invoices/{inv['id']}/approve", headers=team["bill"]).status_code == 200
    joseph = db_session.get(Patient, pid)
    assert "R 500.00" in assistant.answer(db_session, joseph, "what do I owe").body
    assert "R 500.00" not in assistant.answer(db_session, db_session.get(Patient, me["id"]), "balance").body


# --- in a conversation -----------------------------------------------------------


def test_an_emergency_reaches_the_nurse_and_reception(client, db_session, team, sarah, expo):  # noqa: F811
    for who in ("nurse", "desk"):
        client.post("/staff-devices", json={"push_token": f"ExponentPushToken[{who}]"}, headers=team[who])
    me, h = sarah
    conv = write(client, h, "booking", "My chest hurts and what time do you open?")
    assert conv["messages"][-1]["action"] == "emergency" and conv["messages"][-1]["body"].startswith(
        EMERGENCY
    )
    urgent = {t.kind: t for t in open_tasks(db_session)}
    assert {k: (t.assigned_role, t.priority) for k, t in urgent.items()} == {
        "medical_message": ("nurse", "urgent"),
        "emergency_message": ("receptionist", "urgent"),
    }
    assert "+27820000001" in urgent["emergency_message"].detail
    assert "chest" not in str([(t.title, t.detail) for t in urgent.values()])
    assert {s["to"] for s in expo.sent} == {"ExponentPushToken[nurse]", "ExponentPushToken[desk]"}
    assert all("Sarah" not in s["title"] + s["body"] and "chest" not in s["body"] for s in expo.sent)
    # Reception phones the patient, but the message is only for nurses and doctors.
    assert client.get("/conversations", headers=team["desk"]).json() == []
    row = client.get("/conversations", headers=team["nurse"]).json()[0]
    assert row["urgent"] is True
    assert client.get("/conversations/summary", headers=team["nurse"]).json() == {"waiting": 1, "urgent": 1}
    reply(client, h, conv["id"], "still chest pain", portal=True)
    assert len(open_tasks(db_session)) == 2
    reply(client, team["nurse"], conv["id"], "An ambulance is on its way.")
    assert open_tasks(db_session) == []


def test_an_emergency_while_reception_is_already_chatting(client, db_session, team, sarah):  # noqa: F811
    _, h = sarah
    conv = write(client, h, "other", "Can I bring my dog?")
    reply(client, team["desk"], conv["id"], "Sorry, no dogs.")
    out = reply(client, h, conv["id"], "ok. actually I can't breathe", portal=True)
    assert out["messages"][-1]["body"].startswith(EMERGENCY)
    assert {t.kind for t in open_tasks(db_session)} == {"medical_message", "emergency_message"}
    assert client.get(f"/conversations/{conv['id']}", headers=team["desk"]).status_code == 404


def test_a_waiting_question_that_turns_into_an_emergency(client, db_session, team, sarah):  # noqa: F811
    _, h = sarah
    conv = write(client, h, "results_or_medical", "About my last visit")
    assert [t.priority for t in open_tasks(db_session)] == ["normal"]
    reply(client, h, conv["id"], "she is unconscious", portal=True)
    assert [t.priority for t in open_tasks(db_session)] == ["urgent", "urgent"]


def test_an_answered_question_makes_no_work(client, db_session, practice, team, sarah):  # noqa: F811
    practice.opening_hours = "Weekdays 08:00 to 17:00"
    db_session.commit()
    _, h = sarah
    conv = write(client, h, "other", "what time do you open")
    assert conv["waiting"] is False and "08:00" in conv["messages"][-1]["body"]
    assert db_session.scalars(select(Task)).all() == []
    assert client.get("/conversations/summary", headers=team["desk"]).json()["waiting"] == 0
    assert db_session.get(Conversation, conv["id"]).topic == "directions_hours"
    # Asking again means the answer didn't help.
    again = reply(client, h, conv["id"], "no, what time do you open?", portal=True)
    assert again["waiting"] is True and again["messages"][-1]["body"] == HANDED_OVER
    # Pressing the button twice is only pressing it twice.
    other = write(client, h, "other", "Opening hours", choice="hours")
    again = reply(client, h, other["id"], "Opening hours", portal=True, choice="hours")
    assert again["waiting"] is False


def test_symptoms_go_to_the_nurse_whatever_topic_was_picked(client, db_session, team, sarah):  # noqa: F811
    conv = write(client, sarah[1], "booking", "Lily has a rash on her tummy")
    assert conv["topic"] == "results_or_medical" and conv["messages"][-1]["action"] == "book"
    assert client.get("/conversations", headers=team["desk"]).json() == []
    assert [t.kind for t in open_tasks(db_session)] == ["medical_message"]


def test_the_same_reply_is_not_repeated_while_they_wait(client, team, sarah):  # noqa: F811
    _, h = sarah
    conv = write(client, h, "other", "Can I bring my dog?")
    out = reply(client, h, conv["id"], "It is a very small dog", portal=True)
    assert [m["sender"] for m in out["messages"]] == ["patient", "assistant", "patient"]


def test_thank_you_is_not_a_question(client, db_session, team, sarah):  # noqa: F811
    _, h = sarah
    conv = write(client, h, "other", "Can I bring my dog?")
    reply(client, team["desk"], conv["id"], "Sorry, no dogs.")
    out = reply(client, h, conv["id"], "Ok thank you!", portal=True)
    assert out["waiting"] is False and open_tasks(db_session) == []
    out = reply(client, h, conv["id"], "thanks but can I tie him outside?", portal=True)
    assert out["waiting"] is True
