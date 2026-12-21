"""Patient messaging that works with or without a smartphone.

The channel is chosen per patient:
  app / whatsapp / email -> smartphone or internet users
  sms                    -> any basic cellphone
  proxy                  -> caregiver or next of kin's phone
  in_person              -> nothing is sent; reception prints a card instead

Sensitive medical details are never put in a message (spec section 4.7).
Messages only say that something is ready and how to get it.
"""

import json
import urllib.request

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
    if not to and channel != ContactChannel.in_person and patient.guardian_patient_id:
        # A child without a number of their own: message the parent.
        parent = db.get(Patient, patient.guardian_patient_id)
        if parent is not None:
            channel, to = _destination(parent)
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


EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"


def send_push(tokens: list[str], title: str, body: str, data: dict | None = None) -> bool:
    """Send a push notification to phones through Expo's push service.

    Returns True if it was handed over. In development ("console" mode) it
    prints instead. Remote push needs a development or store build of the app;
    Expo Go on Android can't receive remote push.
    """
    if not tokens:
        return False
    if get_settings().sms_provider == "console":
        print(f"[push -> {len(tokens)} device(s)] {title}: {body}", flush=True)
        return True
    messages = [{"to": t, "title": title, "body": body, "data": data or {}, "sound": "default",
                 "priority": "high", "channelId": "default"} for t in tokens]
    req = urllib.request.Request(
        EXPO_PUSH_URL, data=json.dumps(messages).encode(), method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except OSError:
        return False


def notify_patient(db: Session, patient: Patient, title: str, body: str,
                   data: dict | None = None) -> OutboundMessage:
    """A phone notification when the patient has the app, otherwise their usual
    channel (SMS, family member, or printed at reception)."""
    from sqlalchemy import select

    from .models import PatientDevice

    owner = patient
    if patient.guardian_patient_id:
        # Children's messages go to the parent's phone.
        owner = db.get(Patient, patient.guardian_patient_id) or patient
    tokens = list(db.scalars(select(PatientDevice.push_token)
                             .where(PatientDevice.patient_id == owner.id)))
    if send_push(tokens, title, body, data):
        msg = OutboundMessage(practice_id=patient.practice_id, patient_id=patient.id,
                              channel=ContactChannel.app, to=f"{len(tokens)} device(s)",
                              body=body, status="sent")
        db.add(msg)
        return msg
    return send_to_patient(db, owner, body)
