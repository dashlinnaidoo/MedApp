"""Messages between patients and the practice: the staff inbox and the patient's side."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from .. import assistant, audit, conversations
from ..conversations import TOPICS, family_ids, find, full_name, topics_for
from ..db import get_db
from ..message_schemas import (
    AssignConversationIn,
    ChoiceOut,
    ConversationDetail,
    ConversationOut,
    ConversationSummary,
    ConversationTaskIn,
    MessageOut,
    PortalConversationDetail,
    PortalConversationIn,
    PortalConversationOut,
    PortalMessageIn,
    StaffConversationIn,
    StaffReplyIn,
    TopicIn,
    TopicOut,
)
from ..models import Conversation, ConversationMessage, Patient, StaffUser, Task
from ..schemas import TaskOut
from ..security import current_user
from ..tasks import CLINICAL_ROLES, OPEN, open_task
from .portal import Me
from .tasks import task_outs

router = APIRouter(prefix="/conversations", tags=["conversations"])
portal_router = APIRouter(prefix="/portal/conversations", tags=["patient portal"])
DB = Annotated[Session, Depends(get_db)]
User = Annotated[StaffUser, Depends(current_user)]
LIST_LIMIT = 200


# --- shared ---------------------------------------------------------------------


def _messages(db: Session, conv: Conversation) -> list[ConversationMessage]:
    return list(
        db.scalars(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conv.id)
            .order_by(ConversationMessage.created_at, ConversationMessage.id)
        )
    )


def _message_out(m: ConversationMessage) -> MessageOut:
    return MessageOut.model_validate(m, from_attributes=True)


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= 120 else line[:119] + "…"


def _last_and_unread(
    db: Session, convs: list[Conversation], side: str
) -> tuple[dict[str, str], dict[str, int]]:
    """The last message of each conversation, and how many this side hasn't read."""
    if not convs:
        return {}, {}
    ids = [c.id for c in convs]
    M = ConversationMessage
    newest = select(M.conversation_id, func.max(M.created_at).label("at")).where(M.conversation_id.in_(ids))
    if side == "staff":  # they want to see the question, not what the automatic reply said to it
        newest = newest.where(M.sender != "assistant")
    newest = newest.group_by(M.conversation_id).subquery()
    rows = db.execute(
        select(M.conversation_id, M.body).join(
            newest, and_(newest.c.conversation_id == M.conversation_id, newest.c.at == M.created_at)
        )
    )
    last = {cid: _short(body) for cid, body in rows}
    if side == "staff":
        read_at, theirs = Conversation.staff_read_at, M.sender == "patient"
    else:
        read_at, theirs = Conversation.patient_read_at, M.sender != "patient"
    unread = db.execute(
        select(M.conversation_id, func.count())
        .join(Conversation, Conversation.id == M.conversation_id)
        .where(M.conversation_id.in_(ids), theirs, or_(read_at.is_(None), M.created_at > read_at))
        .group_by(M.conversation_id)
    )
    return last, {cid: n for cid, n in unread}


def _names(db: Session, ids: set[str]) -> dict[str, str]:
    return {p.id: full_name(p) for p in db.scalars(select(Patient).where(Patient.id.in_(ids)))} if ids else {}


# --- the practice's inbox ---------------------------------------------------------


def _task_of():
    """Joins the open task behind each waiting conversation."""
    return and_(
        Task.practice_id == Conversation.practice_id,
        Task.dedupe_key == "conversation:" + Conversation.id,
        Task.status.in_(OPEN),
    )


def _outs(db: Session, user: StaffUser, convs: list[Conversation]) -> list[ConversationOut]:
    last, unread = _last_and_unread(db, convs, "staff")
    names = _names(db, {c.patient_id for c in convs})
    staff = {u.id: u for u in db.scalars(select(StaffUser).where(StaffUser.practice_id == user.practice_id))}
    keys = [f"conversation:{c.id}" for c in convs]
    tasks = {
        t.dedupe_key: t
        for t in db.scalars(
            select(Task).where(
                Task.practice_id == user.practice_id, Task.dedupe_key.in_(keys), Task.status.in_(OPEN)
            )
        )
    }
    out = []
    for c in convs:
        task = tasks.get(f"conversation:{c.id}")
        person = staff.get(c.assigned_to_id)
        person = person if person is not None and person.is_active else None
        out.append(
            ConversationOut(
                id=c.id,
                patient_id=c.patient_id,
                patient_name=names.get(c.patient_id, ""),
                topic=c.topic,
                topic_label=TOPICS[c.topic].label,
                clinical=TOPICS[c.topic].clinical,
                status=c.status,
                needs_staff=c.needs_staff,
                urgent=task is not None and task.priority == "urgent",
                due_at=task.due_at if task is not None else None,
                assigned_to_id=person.id if person else None,
                assigned_to_name=person.full_name if person else "",
                unread=unread.get(c.id, 0),
                last_message_at=c.last_message_at,
                preview=last.get(c.id, ""),
            )
        )
    return out


def _detail(db: Session, user: StaffUser, conv: Conversation) -> ConversationDetail:
    about = db.get(Patient, conv.patient_id)
    reader = db.get(Patient, about.guardian_patient_id) if about.guardian_patient_id else about
    return ConversationDetail(
        **_outs(db, user, [conv])[0].model_dump(),
        reader_name=full_name(reader),
        phone=reader.mobile_number,
        messages=[_message_out(m) for m in _messages(db, conv)],
    )


@router.get("", response_model=list[ConversationOut])
def inbox(
    user: User,
    db: DB,
    status: Literal["waiting", "open", "closed", "all"] = "all",
    mine: bool = False,
    topic: str | None = None,
    patient_id: str | None = None,
):
    """Possible emergencies first. Waiting patients are listed longest wait first,
    everything else newest first."""
    stmt = (
        select(Conversation)
        .outerjoin(Task, _task_of())
        .where(Conversation.practice_id == user.practice_id, Conversation.topic.in_(topics_for(user.role)))
    )
    if status == "waiting":
        stmt = stmt.where(Conversation.needs_staff.is_(True))
    elif status != "all":
        stmt = stmt.where(Conversation.status == status)
    if mine:
        stmt = stmt.where(Conversation.assigned_to_id == user.id)
    if topic:
        stmt = stmt.where(Conversation.topic == topic)
    if patient_id:
        stmt = stmt.where(Conversation.patient_id == patient_id)
    urgent_first = case((Task.priority == "urgent", 0), else_=1)
    order = (
        (urgent_first, Task.due_at, Conversation.last_message_at)
        if status == "waiting"
        else (urgent_first, Conversation.last_message_at.desc())
    )
    return _outs(db, user, list(db.scalars(stmt.order_by(*order, Conversation.id).limit(LIST_LIMIT))))


@router.get("/summary", response_model=ConversationSummary)
def summary(user: User, db: DB):
    """How many patients are waiting for an answer this person can give."""
    here = (
        select(func.count())
        .select_from(Conversation)
        .outerjoin(Task, _task_of())
        .where(
            Conversation.practice_id == user.practice_id,
            Conversation.topic.in_(topics_for(user.role)),
            Conversation.needs_staff.is_(True),
        )
    )
    return ConversationSummary(
        waiting=db.scalar(here), urgent=db.scalar(here.where(Task.priority == "urgent"))
    )


@router.get("/topics", response_model=list[TopicOut])
def staff_topics(user: User):
    return [
        TopicOut(topic=k, label=TOPICS[k].label, clinical=TOPICS[k].clinical) for k in topics_for(user.role)
    ]


@router.post("", response_model=ConversationDetail, status_code=201)
def write_first(body: StaffConversationIn, user: User, db: DB):
    """The practice starts a conversation with a patient."""
    p = db.get(Patient, body.patient_id)
    if p is None or p.practice_id != user.practice_id:
        raise HTTPException(404, "Patient not found")
    conv = conversations.start_from_staff(db, user, p, body.topic, body.body, request_id=body.request_id)
    db.commit()
    return _detail(db, user, conv)


@router.get("/{conversation_id}", response_model=ConversationDetail)
def read(conversation_id: str, user: User, db: DB):
    """Opening it marks it as read for the whole team."""
    conv = find(db, user, conversation_id)
    out = _detail(db, user, conv)
    if conversations.mark_read(conv, out.last_message_at, "staff"):
        conversations._changed(db, conv, user.id, "view")
        db.commit()
    return out


@router.post("/{conversation_id}/messages", response_model=ConversationDetail, status_code=201)
def answer(conversation_id: str, body: StaffReplyIn, user: User, db: DB):
    conv = find(db, user, conversation_id)
    conversations.reply_staff(
        db, conv, user, body.body, seen_message_id=body.seen_message_id, request_id=body.request_id
    )
    db.commit()
    return _detail(db, user, conv)


@router.post("/{conversation_id}/assign", response_model=ConversationDetail)
def assign(conversation_id: str, body: AssignConversationIn, user: User, db: DB):
    conv = find(db, user, conversation_id)
    person = None
    if body.assigned_to_id:
        person = db.get(StaffUser, body.assigned_to_id)
        if person is None or person.practice_id != user.practice_id:
            raise HTTPException(404, "Staff member not found")
        if not person.is_active:
            raise HTTPException(422, f"{person.full_name} no longer works here. Please choose someone else.")
    conversations.assign(db, conv, user, person)
    db.commit()
    return _detail(db, user, conv)


@router.post("/{conversation_id}/topic", status_code=204)
def change_topic(conversation_id: str, body: TopicIn, user: User, db: DB):
    """Reception passes a medical question on this way, and then no longer sees it."""
    conversations.change_topic(db, find(db, user, conversation_id), user, body.topic)
    db.commit()


@router.post("/{conversation_id}/close", response_model=ConversationDetail)
def close(conversation_id: str, user: User, db: DB):
    conv = find(db, user, conversation_id)
    conversations.close(db, conv, user)
    db.commit()
    return _detail(db, user, conv)


@router.post("/{conversation_id}/task", response_model=TaskOut, status_code=201)
def add_task(conversation_id: str, body: ConversationTaskIn, user: User, db: DB):
    """Something to do because of this conversation. Only doctors and nurses can open
    a medical conversation from their task; others get a link to the patient."""
    conv = find(db, user, conversation_id)
    role = (body.assigned_role or user.role).value
    hidden = conv.topic not in topics_for(body.assigned_role or user.role)
    clinical = TOPICS[conv.topic].clinical and role in CLINICAL_ROLES
    t = open_task(
        db,
        user.practice_id,
        "clinical" if clinical else "general",
        body.title,
        role=role,
        dedupe_key=f"from_conversation:{user.id}:{body.request_id}" if body.request_id else None,
        due_at=body.due_at,
        patient_id=conv.patient_id,
        related=("conversation", conv.id),
        link=f"/patients/{conv.patient_id}" if hidden else f"/messages?id={conv.id}",
        created_by=user.id,
    )
    audit.record(
        db,
        practice_id=user.practice_id,
        actor=user.id,
        action="task",
        entity="conversation",
        entity_id=conv.id,
        detail={"task_id": t.id},
    )
    db.commit()
    return task_outs(db, user.practice_id, [t])[0]


# --- the patient's side --------------------------------------------------------------


def _portal_outs(db: Session, convs: list[Conversation]) -> list[PortalConversationOut]:
    last, unread = _last_and_unread(db, convs, "patient")
    names = _names(db, {c.patient_id for c in convs})
    return [
        PortalConversationOut(
            id=c.id,
            patient_id=c.patient_id,
            patient_name=names.get(c.patient_id, ""),
            topic=c.topic,
            topic_label=TOPICS[c.topic].label,
            status=c.status,
            waiting=c.needs_staff,
            unread=unread.get(c.id, 0),
            last_message_at=c.last_message_at,
            preview=last.get(c.id, ""),
        )
        for c in convs
    ]


def _portal_detail(db: Session, conv: Conversation) -> PortalConversationDetail:
    messages = _messages(db, conv)
    return PortalConversationDetail(
        **_portal_outs(db, [conv])[0].model_dump(),
        with_a_person=conv.status == "open" and any(m.sender == "staff" for m in messages),
        messages=[_message_out(m) for m in messages],
    )


def _mine(db: Session, patient: Patient, conversation_id: str) -> Conversation:
    conv = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.practice_id == patient.practice_id,
            Conversation.patient_id.in_(family_ids(db, patient)),
        )
    )
    if conv is None:
        raise HTTPException(404, "Conversation not found")
    return conv


@portal_router.get("", response_model=list[PortalConversationOut])
def my_conversations(patient: Me, db: DB):
    """This family's conversations, newest first."""
    rows = db.scalars(
        select(Conversation)
        .where(
            Conversation.practice_id == patient.practice_id,
            Conversation.patient_id.in_(family_ids(db, patient)),
        )
        .order_by(Conversation.last_message_at.desc(), Conversation.id)
        .limit(LIST_LIMIT)
    )
    return _portal_outs(db, list(rows))


@portal_router.get("/choices", response_model=list[ChoiceOut])
def choices(patient: Me):
    """The quick buttons above the message box."""
    return [ChoiceOut(choice=k, text=c.text) for k, c in assistant.CHOICES.items()]


@portal_router.get("/topics", response_model=list[TopicOut])
def topics(patient: Me):
    return [TopicOut(topic=k, label=t.label, clinical=t.clinical) for k, t in TOPICS.items()]


@portal_router.post("", response_model=PortalConversationDetail, status_code=201)
def ask(body: PortalConversationIn, patient: Me, db: DB):
    conv = conversations.start_from_portal(
        db,
        patient,
        body.topic,
        body.body,
        about_id=body.about_id,
        choice=body.choice,
        request_id=body.request_id,
    )
    db.commit()
    return _portal_detail(db, conv)


@portal_router.get("/{conversation_id}", response_model=PortalConversationDetail)
def my_conversation(conversation_id: str, patient: Me, db: DB):
    conv = _mine(db, patient, conversation_id)
    out = _portal_detail(db, conv)
    if conversations.mark_read(conv, out.last_message_at, "patient"):
        audit.record(
            db,
            practice_id=conv.practice_id,
            actor=f"patient:{patient.id}",
            action="view",
            entity="conversation",
            entity_id=conv.id,
        )
        db.commit()
    return out


@portal_router.post("/{conversation_id}/messages", response_model=PortalConversationDetail, status_code=201)
def write_again(conversation_id: str, body: PortalMessageIn, patient: Me, db: DB):
    conv = _mine(db, patient, conversation_id)
    conversations.reply_patient(db, conv, patient, body.body, choice=body.choice, request_id=body.request_id)
    db.commit()
    return _portal_detail(db, conv)
