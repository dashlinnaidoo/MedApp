"""Messages to patients and staff.

``notify_patient`` is the one way to message a patient. When they have the app,
their phone gets a notification. Otherwise the message goes by their usual
channel:
  sms / whatsapp / email -> their own number or address
  proxy                  -> caregiver or next of kin's phone
  in_person              -> nothing is sent; reception prints it instead

Every message is also kept, so patients can read it again under "Messages" in
the app and on the patient website, even when the notification never arrived.

Notifications go out after the change that caused them is saved: a change that
is undone tells nobody, and a slow push server doesn't hold anything up.

Sensitive medical details are never put in a message (spec section 4.7).
Messages only say that something is ready and how to get it.
"""

import http.client
import json
import logging
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .after_commit import after_commit, fresh_session
from .config import get_settings
from .models import ContactChannel, OutboundMessage, Patient, PatientDevice, StaffDevice, StaffUser

log = logging.getLogger(__name__)
SIGN_IN_CODE = "Sign-in code"  # title of messages that must never be shown again
NEW_MESSAGE = "New message"  # title of the notice about a conversation, which patients read there
EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
EXPO_BATCH = 100
_senders = ThreadPoolExecutor(max_workers=4, thread_name_prefix="push")


# --- phone notifications ---------------------------------------------------


@dataclass
class PushResult:
    """True when at least one phone's notification was accepted."""

    ok: bool = False
    # Phones where the app was removed, so they can be forgotten.
    gone: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.ok


def send_push(tokens: list[str], title: str, body: str, data: dict | None = None) -> PushResult:
    """Send a push notification to phones through Expo's push service, now.

    Remote push needs a development or store build of the app; Expo Go on
    Android can't receive it.
    """
    result = PushResult()
    if not tokens:
        return result
    if get_settings().push_provider == "console":
        if not get_settings().is_demo:
            return result  # nothing was sent, and a sign-in code must not end up in the log
        print(f"[push -> {len(tokens)} device(s)] {title}: {body}", flush=True)
        return PushResult(ok=True)
    for i in range(0, len(tokens), EXPO_BATCH):
        batch = tokens[i : i + EXPO_BATCH]
        messages = [
            {
                "to": t,
                "title": title,
                "body": body,
                "data": data or {},
                "sound": "default",
                "priority": "high",
                "channelId": "default",
            }
            for t in batch
        ]
        req = urllib.request.Request(
            EXPO_PUSH_URL,
            data=json.dumps(messages).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                tickets = json.loads(resp.read())["data"]
            for token, ticket in zip(batch, tickets, strict=False):
                if ticket.get("status") == "ok":
                    result.ok = True
                elif (ticket.get("details") or {}).get("error") == "DeviceNotRegistered":
                    result.gone.append(token)
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("Push messages not sent: %s", type(e).__name__)
    return result


def forget_devices(db: Session, tokens: list[str]) -> None:
    for model in (PatientDevice, StaffDevice):
        db.execute(
            delete(model).where(model.push_token.in_(tokens)).execution_options(synchronize_session=False)
        )


def _in_background(fn: Callable[[], None]) -> None:
    if get_settings().push_provider == "console":
        fn()
    else:
        _senders.submit(fn)


def _push_after_save(
    db: Session,
    tokens: list[str],
    title: str,
    body: str,
    data: dict | None,
    finish: Callable[[Session, bool], None] | None = None,
) -> None:
    new_session = fresh_session(db)

    def send() -> None:
        try:
            result = send_push(tokens, title, body, data)
            if finish is None and not result.gone:
                return
            with new_session() as s:
                if result.gone:
                    forget_devices(s, result.gone)
                if finish is not None:
                    finish(s, result.ok)
                s.commit()
        except Exception:
            log.exception("Push messages failed")

    after_commit(db, lambda: _in_background(send))


# --- patients --------------------------------------------------------------


def _destination(patient: Patient) -> tuple[ContactChannel, str | None]:
    ch = patient.contact_channel
    if ch == ContactChannel.proxy:
        return ch, patient.proxy_mobile
    if ch == ContactChannel.email:
        return ch, patient.email
    if ch == ContactChannel.in_person:
        return ch, None
    return ch, patient.mobile_number


def _usual_channel(patient: Patient, guardian: Patient | None) -> tuple[ContactChannel, str | None]:
    channel, to = _destination(patient)
    if not to and channel != ContactChannel.in_person and guardian is not None:
        # A child without a number of their own: message the parent.
        return _destination(guardian)
    return channel, to


def _hand_over(msg: OutboundMessage, channel: ContactChannel, to: str | None) -> None:
    """Send by SMS, email or WhatsApp, or leave it for reception to print."""
    msg.channel, msg.to = channel, to
    if channel == ContactChannel.in_person or not to:
        msg.status = "print_at_reception"
    elif get_settings().shows_codes:
        # Development: print instead of sending, so sign-in codes show in the API terminal.
        print(f"[{channel.value} -> {to}] {msg.body}", flush=True)
        msg.status = "sent"
    else:
        # Production: hand off to a background worker that calls the
        # SMS / WhatsApp / email provider, with retries.
        msg.status = "queued"


def notify_patient(
    db: Session, patient: Patient, title: str, body: str, data: dict | None = None
) -> OutboundMessage:
    """Message a patient. ``data`` says what it is about, e.g.
    ``{"type": "visit_summary", "consultation_id": ...}``, so tapping it opens
    the right screen. The caller commits; the message goes out after that."""
    guardian = db.get(Patient, patient.guardian_patient_id) if patient.guardian_patient_id else None
    # Children's messages go to the parent's phone.
    tokens = list(
        db.scalars(
            select(PatientDevice.push_token).where(PatientDevice.patient_id == (guardian or patient).id)
        )
    )
    channel, to = _usual_channel(patient, guardian)
    msg = OutboundMessage(
        practice_id=patient.practice_id,
        patient_id=patient.id,
        channel=channel,
        to=to,
        title=title,
        body=body,
        data=data,
    )
    db.add(msg)
    # A caregiver must hear even if the patient has the app, and someone who asked for
    # paper still gets paper. When the "caregiver" is the parent, the app reaches them.
    someone_else = channel == ContactChannel.proxy and (guardian is None or to != guardian.mobile_number)
    if someone_else or channel == ContactChannel.in_person or not tokens:
        _hand_over(msg, channel, to)
        if tokens:
            _push_after_save(db, tokens, title, body, data)
        return msg

    msg.channel, msg.to, msg.status = ContactChannel.app, f"{len(tokens)} device(s)", "queued"
    db.flush()  # gives the message its id
    msg_id = msg.id

    def finish(s: Session, delivered: bool) -> None:
        m = s.get(OutboundMessage, msg_id)
        if m is None:
            return
        if delivered:
            m.status = "sent"
        else:
            _hand_over(m, channel, to)

    _push_after_save(db, tokens, title, body, data, finish)
    return msg


def send_to_patient(db: Session, patient: Patient, body: str) -> OutboundMessage:
    return notify_patient(db, patient, "MediFlow", body)


def send_sms(db: Session, patient: Patient, to: str, body: str, title: str = SIGN_IN_CODE) -> OutboundMessage:
    """An SMS to exactly this number: only for one-time codes."""
    msg = OutboundMessage(practice_id=patient.practice_id, patient_id=patient.id, title=title, body=body)
    _hand_over(msg, ContactChannel.sms, to)
    db.add(msg)
    return msg


# --- staff -----------------------------------------------------------------


def notify_staff(db: Session, staff_ids: list[str], title: str, body: str, data: dict | None = None) -> int:
    """A phone notification to staff who use the app, sent after the caller
    commits. Returns how many phones. Staff also have the Tasks page, so nothing
    is kept here. Never put a patient's details in it: phones show it when locked."""
    if not staff_ids:
        return 0
    tokens = list(
        db.scalars(
            select(StaffDevice.push_token)
            .join(StaffUser, StaffUser.id == StaffDevice.staff_id)
            .where(StaffDevice.staff_id.in_(staff_ids), StaffUser.is_active.is_(True))
        )
    )
    if tokens:
        _push_after_save(db, tokens, title, body, data)
    return len(tokens)
