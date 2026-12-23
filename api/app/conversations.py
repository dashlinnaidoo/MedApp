"""Messages between a patient and the practice.

A conversation belongs to the patient it is about. A parent writes about a child,
and reaches the conversation as the child's main member.

    conv = start(db, patient, "booking", "Can I bring my son too?")

``start`` and ``reply_patient`` let the automatic reply (``app.assistant``) answer
first. What it can't answer waits for a person, and there is always exactly one open
task for a waiting conversation (``conversation:{id}``). A staff reply or closing the
conversation ends the task. Nothing here commits; the caller does.

Medical topics are only for doctors and nurses. A notification never says what a
message is about.
"""

import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from . import assistant, audit
from .after_commit import after_commit
from .models import Conversation, ConversationMessage, Patient, Practice, Role, StaffUser, Task
from .notifications import NEW_MESSAGE, notify_patient
from .realtime import hub
from .services import reserve_patient
from .tasks import OPEN, change, close_tasks, open_task, staff_in_role
from .working_hours import add_working_hours

MAX_BODY = 2000
MESSAGES_AN_HOUR = 20
ANSWER_WITHIN_HOURS = 4
EMERGENCY_WITHIN = timedelta(minutes=15)
ASSISTANT_NAME = "Automatic reply"


@dataclass(frozen=True)
class Topic:
    label: str
    # Only doctors and nurses see these, as with clinical tasks.
    clinical: bool = False


TOPICS: dict[str, Topic] = {
    "booking": Topic("Bookings"),
    "account": Topic("Account and prices"),
    "repeat_prescription": Topic("Repeat prescription", clinical=True),
    "results_or_medical": Topic("Results or medical question", clinical=True),
    "directions_hours": Topic("Directions and opening hours"),
    "other": Topic("Something else"),
}


# --- who sees what -----------------------------------------------------------


def topics_for(role: Role) -> list[str]:
    if role in (Role.doctor, Role.nurse, Role.system_admin):
        return list(TOPICS)
    if role == Role.billing_admin:
        return ["account"]
    return [k for k, t in TOPICS.items() if not t.clinical]


def find(db: Session, user: StaffUser, conversation_id: str) -> Conversation:
    conv = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.practice_id == user.practice_id,
            Conversation.topic.in_(topics_for(user.role)),
        )
    )
    if conv is None:
        raise HTTPException(404, "Conversation not found")
    return conv


def family_ids(db: Session, patient: Patient) -> list[str]:
    """The patient and their dependants."""
    return list(
        db.scalars(
            select(Patient.id).where(
                Patient.practice_id == patient.practice_id,
                or_(Patient.id == patient.id, Patient.guardian_patient_id == patient.id),
            )
        )
    )


# --- writing -------------------------------------------------------------------


def clean(body: str) -> str:
    """Characters that no database or screen can use are dropped."""
    text = "".join(
        ch
        for ch in body.replace("\r\n", "\n")
        if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cs")
    ).strip()
    if not any(unicodedata.category(ch)[0] not in "CZ" for ch in text):
        raise HTTPException(422, "Write a message first.")
    if len(text) > MAX_BODY:
        raise HTTPException(422, f"That message is too long. Please keep it under {MAX_BODY} characters.")
    return text


def _known(topic: str) -> str:
    if topic not in TOPICS:
        raise HTTPException(422, "Choose what the message is about.")
    return topic


def _id_for(actor: str, request_id: str | None) -> str:
    """The same tap sent twice gets the same id, so it is only saved once."""
    if not request_id:
        return str(uuid.uuid4())
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mediflow:{actor}:{request_id}"))


def _exists(db: Session, model, id_: str):
    db.flush()
    return db.scalar(select(model).where(model.id == id_))


def _lock(db: Session, conv: Conversation) -> None:
    """Changes to one conversation wait for each other until commit."""
    db.flush()
    db.execute(
        update(Conversation)
        .where(Conversation.id == conv.id)
        .values(status=Conversation.status)
        .execution_options(synchronize_session=False)
    )
    db.refresh(conv)


def _say(
    db: Session,
    conv: Conversation,
    sender: str,
    name: str,
    body: str,
    *,
    action: str | None = None,
    id_: str | None = None,
) -> ConversationMessage:
    # Always later than the message before it, so the order never depends on the clock.
    at = max(datetime.now(timezone.utc), conv.last_message_at + timedelta(microseconds=1))
    msg = ConversationMessage(
        id=id_ or str(uuid.uuid4()),
        practice_id=conv.practice_id,
        conversation_id=conv.id,
        sender=sender,
        sender_name=name,
        body=body,
        action=action,
        created_at=at,
    )
    db.add(msg)
    conv.last_message_at = at
    db.flush()
    return msg


def _changed(db: Session, conv: Conversation, actor: str, action: str, **detail) -> None:
    db.flush()
    audit.record(
        db,
        practice_id=conv.practice_id,
        actor=actor,
        action=action,
        entity="conversation",
        entity_id=conv.id,
        detail=detail,
    )
    practice_id = conv.practice_id
    after_commit(
        db,
        lambda: hub.notify(practice_id, {"type": "conversations.changed"}),
        once=f"conversations:{practice_id}",
    )


def _new(db: Session, about: Patient, topic: str, id_: str) -> Conversation:
    now = datetime.now(timezone.utc)
    conv = Conversation(
        id=id_,
        practice_id=about.practice_id,
        patient_id=about.id,
        topic=topic,
        subject="",
        status="open",
        needs_staff=False,
        created_at=now,
        last_message_at=now,
    )
    db.add(conv)
    db.flush()
    return conv


def full_name(p: Patient) -> str:
    return f"{p.first_name} {p.last_name}"


# --- the patient's side ---------------------------------------------------------


def start(
    db: Session, patient: Patient, topic: str, body: str, *, about_id: str | None = None
) -> Conversation:
    """A patient asks the practice something. ``about_id`` is the dependant it is
    about, when it isn't themselves. The automatic reply answers if it can."""
    return start_from_portal(db, patient, topic, body, about_id=about_id)


def start_from_portal(
    db: Session,
    patient: Patient,
    topic: str,
    body: str,
    *,
    about_id: str | None = None,
    choice: str | None = None,
    request_id: str | None = None,
) -> Conversation:
    """``start``, for a screen: with the quick button pressed and safe to repeat."""
    _known(topic)
    text = clean(body)
    about = db.get(Patient, about_id) if about_id and about_id != patient.id else patient
    if about is None or about.practice_id != patient.practice_id or about.id not in family_ids(db, patient):
        raise HTTPException(404, "Patient not found")
    actor = f"patient:{patient.id}"
    db.flush()
    reserve_patient(db, patient.id)
    conv_id = _id_for(actor, f"start:{request_id}" if request_id else None)
    before = _exists(db, Conversation, conv_id)
    if before is not None:
        return before
    _limit(db, patient, text)
    conv = _new(db, about, topic, conv_id)
    _patient_wrote(db, conv, patient, text, choice, None)
    _changed(db, conv, actor, "create", topic=conv.topic)
    return conv


def reply_patient(
    db: Session,
    conv: Conversation,
    patient: Patient,
    body: str,
    *,
    choice: str | None = None,
    request_id: str | None = None,
) -> Conversation:
    """The patient writes again. A closed conversation opens again."""
    text = clean(body)
    actor = f"patient:{patient.id}"
    db.flush()
    reserve_patient(db, patient.id)
    _lock(db, conv)
    msg_id = _id_for(actor, f"message:{conv.id}:{request_id}" if request_id else None)
    if _exists(db, ConversationMessage, msg_id) is not None:
        return conv
    _limit(db, patient, text)
    _patient_wrote(db, conv, patient, text, choice, msg_id)
    _changed(db, conv, actor, "message")
    return conv


def _limit(db: Session, patient: Patient, text: str) -> None:
    sent = db.scalar(
        select(func.count())
        .select_from(ConversationMessage)
        .join(Conversation, Conversation.id == ConversationMessage.conversation_id)
        .where(
            Conversation.practice_id == patient.practice_id,
            Conversation.patient_id.in_(family_ids(db, patient)),
            ConversationMessage.sender == "patient",
            ConversationMessage.created_at > datetime.now(timezone.utc) - timedelta(hours=1),
        )
    )
    # Someone in danger still gets the emergency numbers.
    if sent >= MESSAGES_AN_HOUR and not assistant.is_emergency(text):
        raise HTTPException(
            429,
            "You've sent a lot of messages in the last hour. If it can't wait, please phone the practice.",
        )


def _patient_wrote(
    db: Session, conv: Conversation, patient: Patient, text: str, choice: str | None, msg_id: str | None
) -> None:
    said = list(
        db.execute(
            select(ConversationMessage.sender, ConversationMessage.body).where(
                ConversationMessage.conversation_id == conv.id
            )
        )
    )
    # Once a person is answering, the automatic reply stays out of it, unless it's an emergency.
    with_a_person = conv.status == "open" and any(sender == "staff" for sender, _ in said)
    conv.status = "open"
    _say(db, conv, "patient", full_name(patient), text, id_=msg_id)
    reply = assistant.answer(db, patient, text, choice)
    if reply.urgent:
        _say(db, conv, "assistant", ASSISTANT_NAME, reply.body, action=reply.action)
        _move(conv, reply.topic or "results_or_medical", db)
        _wait_for_staff(db, conv, urgent=True)
    elif with_a_person:
        if reply.body or reply.handover:  # not after a plain "thank you"
            _wait_for_staff(db, conv)
    else:
        repeated = ("assistant", reply.body) in {(s, b) for s, b in said}
        # The same answer again didn't help the first time, so a person must look.
        stuck = repeated and not choice and not reply.handover
        if stuck:
            reply = assistant.Answer(assistant.HANDED_OVER, handover=True, topic=reply.topic)
            repeated = ("assistant", reply.body) in {(s, b) for s, b in said}
        if reply.topic and (conv.topic == "other" or TOPICS[reply.topic].clinical):
            _move(conv, reply.topic, db)
        if reply.body and not (repeated and conv.needs_staff):
            _say(db, conv, "assistant", ASSISTANT_NAME, reply.body, action=reply.action)
        if reply.handover:
            _wait_for_staff(db, conv)
    conv.patient_read_at = conv.last_message_at  # they are looking at it now
    db.flush()


# --- the practice's side ----------------------------------------------------------


def start_from_staff(
    db: Session, user: StaffUser, patient: Patient, topic: str, body: str, *, request_id: str | None = None
) -> Conversation:
    """The practice writes to a patient first."""
    if _known(topic) not in topics_for(user.role):
        raise HTTPException(403, "Your role can't write to patients about this")
    text = clean(body)
    reader = db.get(Patient, patient.guardian_patient_id) if patient.guardian_patient_id else patient
    if not reader.mobile_number:
        raise HTTPException(
            422,
            f"{full_name(reader)} has no cellphone number on file, so can't sign in to read messages. "
            "Please phone or speak to them instead.",
        )
    db.flush()
    reserve_patient(db, patient.id)
    conv_id = _id_for(user.id, f"start:{request_id}" if request_id else None)
    before = _exists(db, Conversation, conv_id)
    if before is not None:
        return before
    conv = _new(db, patient, topic, conv_id)
    _staff_said(db, conv, user, text, None)
    _changed(db, conv, user.id, "create", topic=topic)
    return conv


def reply_staff(
    db: Session,
    conv: Conversation,
    user: StaffUser,
    body: str,
    *,
    seen_message_id: str | None = None,
    request_id: str | None = None,
) -> Conversation:
    """Answer the patient. ``seen_message_id`` is the last message on the writer's
    screen: if a colleague has answered since, nothing is sent."""
    text = clean(body)
    _lock(db, conv)
    if conv.topic not in topics_for(user.role):  # passed on while they were typing
        raise HTTPException(404, "Conversation not found")
    msg_id = _id_for(user.id, f"message:{conv.id}:{request_id}" if request_id else None)
    if _exists(db, ConversationMessage, msg_id) is not None:
        return conv
    seen = db.get(ConversationMessage, seen_message_id) if seen_message_id else None
    if seen is not None and seen.conversation_id == conv.id:
        newer = db.scalar(
            select(ConversationMessage.sender_name)
            .where(
                ConversationMessage.conversation_id == conv.id,
                ConversationMessage.sender == "staff",
                ConversationMessage.created_at > seen.created_at,
            )
            .order_by(ConversationMessage.created_at.desc())
            .limit(1)
        )
        if newer is not None:
            raise HTTPException(
                409, f"{newer} has just answered. Read that first, then send yours if it's still needed."
            )
    _staff_said(db, conv, user, text, msg_id)
    _changed(db, conv, user.id, "reply")
    return conv


def _staff_said(db: Session, conv: Conversation, user: StaffUser, text: str, msg_id: str | None) -> None:
    conv.status = "open"
    _say(db, conv, "staff", user.full_name, text, id_=msg_id)
    conv.staff_read_at = conv.last_message_at
    _nobody_waits(db, conv, f"Answered by {user.full_name}", user.id)
    practice = db.get(Practice, conv.practice_id)
    notify_patient(
        db,
        db.get(Patient, conv.patient_id),
        NEW_MESSAGE,
        f"You have a new message from {practice.name}. "
        "Open Messages in the practice app or website to read it.",
        {"type": "conversation", "conversation_id": conv.id},
    )


def close(db: Session, conv: Conversation, user: StaffUser) -> None:
    _lock(db, conv)
    if conv.status == "closed":
        return
    conv.status = "closed"
    _nobody_waits(db, conv, f"Closed by {user.full_name}", user.id)
    _changed(db, conv, user.id, "close")


def assign(db: Session, conv: Conversation, user: StaffUser, person: StaffUser | None) -> None:
    """Give it to a colleague, or (with no one) back to everyone who answers this topic."""
    _lock(db, conv)
    if person is not None and conv.topic not in topics_for(person.role):
        who = "a doctor or a nurse" if TOPICS[conv.topic].clinical else "reception, a doctor or a nurse"
        raise HTTPException(422, f"{person.full_name} can't see messages on this topic. Please choose {who}.")
    conv.assigned_to_id = person.id if person else None
    task = _open_task(db, conv)
    if task is not None and task.assigned_to_id != conv.assigned_to_id:
        note = f"Given to {person.full_name}." if person else "Anyone in the role can take it."
        change(db, task, "assigned", user.id, note, assigned_to_id=conv.assigned_to_id, status="open")
    _changed(db, conv, user.id, "assign", to=conv.assigned_to_id)


def change_topic(db: Session, conv: Conversation, user: StaffUser, topic: str) -> None:
    _known(topic)
    _lock(db, conv)
    if TOPICS[conv.topic].clinical and not TOPICS[topic].clinical:
        raise HTTPException(
            422,
            "Medical messages stay with the doctors and nurses. To ask reception for something, add a task.",
        )
    if topic == conv.topic:
        return
    was = conv.topic
    _move(conv, topic, db)
    if conv.needs_staff:
        _wait_for_staff(db, conv)
    _changed(db, conv, user.id, "topic", was=was, now=topic)


def mark_read(conv: Conversation, up_to: datetime, side: str) -> bool:
    """True when there was something new. Never goes back in time."""
    column = f"{side}_read_at"
    before = getattr(conv, column)
    if before is not None and before >= up_to:
        return False
    setattr(conv, column, up_to)
    return True


# --- the task behind a waiting conversation -----------------------------------------


def _key(conv: Conversation) -> str:
    return f"conversation:{conv.id}"


def _urgent_key(conv: Conversation) -> str:
    return f"conversation_urgent:{conv.id}"


def _open_task(db: Session, conv: Conversation) -> Task | None:
    db.flush()
    return db.scalar(
        select(Task).where(
            Task.practice_id == conv.practice_id, Task.dedupe_key == _key(conv), Task.status.in_(OPEN)
        )
    )


def _role(db: Session, practice_id: str, *roles: str) -> str:
    """The first of these roles that somebody here has."""
    return next((r for r in roles if staff_in_role(db, practice_id, r)), roles[0])


def _move(conv: Conversation, topic: str, db: Session) -> None:
    conv.topic = topic
    if conv.assigned_to_id and topic not in topics_for(db.get(StaffUser, conv.assigned_to_id).role):
        conv.assigned_to_id = None


def _phone_now(db: Session, conv: Conversation, about: Patient, now: datetime) -> None:
    reader = db.get(Patient, about.guardian_patient_id) if about.guardian_patient_id else about
    open_task(
        db,
        conv.practice_id,
        "emergency_message",
        f"Phone {full_name(about)} now: possible emergency",
        role=_role(db, conv.practice_id, "receptionist", "practice_manager", "doctor"),
        dedupe_key=_urgent_key(conv),
        priority="urgent",
        due_at=now + EMERGENCY_WITHIN,
        detail=(
            f"They sent a message that may be about an emergency. Phone {full_name(reader)} on "
            f"{reader.mobile_number or 'the number on file'}, and make sure a nurse or doctor knows. "
            "The message itself is only shown to the nurses and doctors."
        ),
        patient_id=conv.patient_id,
        related=("conversation", conv.id),
        link=f"/patients/{conv.patient_id}",
    )


def _wait_for_staff(db: Session, conv: Conversation, *, urgent: bool = False) -> None:
    """There is one open task while the patient waits. A second message doesn't
    move the deadline; an emergency goes to every nurse, and to reception."""
    conv.needs_staff = True
    clinical = TOPICS[conv.topic].clinical
    kind = "medical_message" if clinical else "patient_message"
    now = datetime.now(timezone.utc)
    task = _open_task(db, conv)
    raised = urgent and (task is None or task.priority != "urgent")
    about = db.get(Patient, conv.patient_id)
    if urgent:
        # Also when the nurse still has the first one: reception may have finished phoning.
        _phone_now(db, conv, about, now)
    if task is not None and task.kind == kind and not raised:
        return
    priority, due = "urgent" if urgent else "normal", None
    if task is not None:
        if not urgent:
            priority, due = task.priority, task.due_at
        close_tasks(db, conv.practice_id, _key(conv), outcome="Passed on to the people who can answer it")
    if urgent:
        conv.assigned_to_id = None  # everyone must see it, not only whoever had it
        due = now + EMERGENCY_WITHIN
    roles = ("nurse", "doctor") if clinical else ("receptionist", "practice_manager")
    title = f"Answer {full_name(about)}'s {'medical message' if clinical else 'message'}"
    open_task(
        db,
        conv.practice_id,
        kind,
        f"Possible emergency: read {full_name(about)}'s message now" if urgent else title,
        role=_role(db, conv.practice_id, *roles),
        dedupe_key=_key(conv),
        assigned_to_id=conv.assigned_to_id,
        priority=priority,
        due_at=due or add_working_hours(db, conv.practice_id, now, ANSWER_WITHIN_HOURS),
        patient_id=conv.patient_id,
        related=("conversation", conv.id),
        link=f"/messages?id={conv.id}",
    )


def _nobody_waits(db: Session, conv: Conversation, outcome: str, actor: str) -> None:
    conv.needs_staff = False
    for key in (_key(conv), _urgent_key(conv)):
        close_tasks(db, conv.practice_id, key, outcome=outcome, actor=actor)
