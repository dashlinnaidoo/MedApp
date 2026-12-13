"""Patient messaging that works with or without a smartphone.

The channel is chosen per patient:
  app / whatsapp / email -> smartphone or internet users
  sms                    -> any basic cellphone
  proxy                  -> caregiver or next of kin's phone
  in_person              -> nothing is sent; reception prints a card instead

Sensitive medical details are never put in a message (spec section 4.7).
Messages only say that something is ready and how to get it.
"""

from sqlalchemy.orm import Session

from .config import get_settings
from .models import ContactChannel, OutboundMessage, Patient


def _destination(patient: Patient) -> tuple[ContactChannel, str | None]:
    ch = patient.contact_channel
    if ch == ContactChannel.proxy:
        return ch, patient.proxy_mobile
    if ch == ContactChannel.email:
        return ch, patient.email
    if ch == ContactChannel.in_person:
        return ch, None
    return ch, patient.mobile_number


def send_to_patient(db: Session, patient: Patient, body: str) -> OutboundMessage:
    channel, to = _destination(patient)
    return _send(db, patient, channel, to, body)


def send_sms(db: Session, patient: Patient, to: str, body: str) -> OutboundMessage:
    return _send(db, patient, ContactChannel.sms, to, body)


def _send(db: Session, patient: Patient, channel: ContactChannel, to: str | None,
          body: str) -> OutboundMessage:
    msg = OutboundMessage(
        practice_id=patient.practice_id,
        patient_id=patient.id,
        channel=channel,
        to=to,
        body=body,
    )
    if channel == ContactChannel.in_person or not to:
        msg.status = "print_at_reception"
    elif get_settings().sms_provider == "console":
        # Development: print instead of sending, so sign-in codes show in the API terminal.
        print(f"[{channel.value} -> {to}] {body}", flush=True)
        msg.status = "sent"
    else:
        # Production: hand off to a background worker that calls the
        # SMS / WhatsApp / email provider, with retries.
        msg.status = "queued"
    db.add(msg)
    return msg
