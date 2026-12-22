"""Demo conversations, and the practice details that the automatic reply uses."""

from datetime import timedelta

from sqlalchemy import select

from .conversations import reply_staff, start
from .models import Conversation, ConversationMessage, Practice, Tariff


def _earlier(db, conv: Conversation, by: timedelta) -> None:
    for m in db.scalars(select(ConversationMessage).where(ConversationMessage.conversation_id == conv.id)):
        m.created_at -= by
    for column in ("created_at", "last_message_at", "staff_read_at", "patient_read_at"):
        if getattr(conv, column) is not None:
            setattr(conv, column, getattr(conv, column) - by)
    db.flush()


def add_conversations(db, practice: Practice, staff: dict, *, sarah, lily, thabo, maria, nomsa) -> None:
    practice.opening_hours = "Monday to Friday: 08:00 to 17:00\nSaturday: 08:00 to 12:00\nSunday: closed"
    practice.directions = "Opposite the Hatfield library. Parking is behind the building, in Hilda Street."
    practice.emergency_note = "After hours, phone the doctor on call on 012 000 0001."
    for t in db.scalars(select(Tariff).where(Tariff.practice_id == practice.id)):
        t.show_to_patients = t.description.startswith("GP consultation")

    hours = start(db, nomsa, "other", "What time do you open on Saturday?")
    _earlier(db, hours, timedelta(days=1, hours=2))

    account = start(db, thabo, "account", "Can I pay the rest of my account in two parts?")
    reply_staff(db, account, staff["billing@demo.test"], "Yes, half now and half at month end is fine. Ask for me at the desk.")
    _earlier(db, account, timedelta(hours=5))

    booking = start(db, sarah, "booking", "Can the doctor also sign Lily's school form at her visit?", about_id=lily.id)
    _earlier(db, booking, timedelta(minutes=50))

    medical = start(db, maria, "results_or_medical", "My new inhaler makes my hands shake. Is that normal?")
    _earlier(db, medical, timedelta(minutes=25))
    db.commit()
