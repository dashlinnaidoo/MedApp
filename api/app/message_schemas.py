"""What the message screens send and receive."""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from .models import Role
from .schemas import FormError

# The real limit is on the trimmed text (conversations.clean); this only stops huge requests.
RAW_LIMIT = 20_000


class MessageIn(BaseModel):
    body: str = Field(max_length=RAW_LIMIT)
    # Made up by the screen for each message, so a double tap sends it once.
    request_id: str | None = Field(default=None, max_length=60)


class PortalMessageIn(MessageIn):
    # The quick button that was pressed, if any (see assistant.CHOICES).
    choice: str | None = Field(default=None, max_length=40)


class PortalConversationIn(PortalMessageIn):
    topic: str = Field(default="other", max_length=40)
    # The dependant it is about, when it isn't the patient.
    about_id: str | None = None


class StaffReplyIn(MessageIn):
    # The last message on the writer's screen, to notice a colleague's answer.
    seen_message_id: str | None = None


class StaffConversationIn(MessageIn):
    patient_id: str
    topic: str = Field(max_length=40)


class AssignConversationIn(BaseModel):
    assigned_to_id: str | None = None


class TopicIn(BaseModel):
    topic: str = Field(max_length=40)


class ConversationTaskIn(BaseModel):
    title: str = Field(max_length=200)
    assigned_role: Role | None = None
    due_at: datetime | None = None
    request_id: str | None = Field(default=None, max_length=60)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, v: str):
        if not v.strip():
            raise FormError("Say what needs to be done.")
        return v.strip()


class MessageOut(BaseModel):
    id: str
    # patient, staff, assistant
    sender: str
    sender_name: str
    body: str
    # The screen its button opens, e.g. "book". "emergency" is shown as an alert.
    action: str | None
    created_at: datetime


class PortalConversationOut(BaseModel):
    id: str
    patient_id: str
    patient_name: str
    topic: str
    topic_label: str
    status: str
    # A person at the practice still has to answer.
    waiting: bool
    unread: int
    last_message_at: datetime
    preview: str


class PortalConversationDetail(PortalConversationOut):
    # Staff have joined in, so quick buttons no longer make sense.
    with_a_person: bool
    messages: list[MessageOut]


class ConversationOut(BaseModel):
    id: str
    patient_id: str
    patient_name: str
    topic: str
    topic_label: str
    clinical: bool
    status: str
    needs_staff: bool
    urgent: bool
    due_at: datetime | None
    assigned_to_id: str | None
    assigned_to_name: str
    unread: int
    last_message_at: datetime
    preview: str


class ConversationDetail(ConversationOut):
    # Who reads the messages: the patient, or the parent of a child.
    reader_name: str
    phone: str | None
    messages: list[MessageOut]


class ConversationSummary(BaseModel):
    waiting: int
    urgent: int


class ChoiceOut(BaseModel):
    choice: str
    text: str


class TopicOut(BaseModel):
    topic: str
    label: str
    clinical: bool
