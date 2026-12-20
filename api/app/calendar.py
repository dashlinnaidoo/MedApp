"""Calendar links for appointments.

Reminders and the apps link to ``/calendar/<id>.ics?t=<signature>``. Opening
the link on a phone adds the appointment to the patient's calendar (Google,
Apple or Outlook), with its own alerts a day and two hours before.

The link carries a signature instead of a sign-in, so it works straight from
an SMS. It reveals only the time and the practice, never why the patient is
coming (spec section 4.7).
"""

import hashlib
import hmac
from datetime import datetime, timedelta, timezone

from .config import get_settings


def signature(appointment_id: str) -> str:
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, f"calendar:{appointment_id}".encode(), hashlib.sha256).hexdigest()[:20]


def calendar_path(appointment_id: str) -> str:
    return f"/calendar/{appointment_id}.ics?t={signature(appointment_id)}"


def calendar_url(appointment_id: str) -> str:
    return get_settings().public_api_url.rstrip("/") + calendar_path(appointment_id)


def _ics_time(dt: datetime) -> str:
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\n", "\\n"))


def ics(*, appointment_id: str, starts_at: datetime, minutes: int, practice_name: str,
        address: str | None, reference: str, cancelled: bool = False) -> str:
    end = starts_at + timedelta(minutes=minutes)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//MediFlow Practice//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{appointment_id}@mediflow",
        f"DTSTAMP:{_ics_time(datetime.now(timezone.utc))}",
        f"DTSTART:{_ics_time(starts_at)}",
        f"DTEND:{_ics_time(end)}",
        f"SUMMARY:{_escape('Appointment at ' + practice_name)}",
        f"DESCRIPTION:{_escape(f'Check-in code {reference}. Check in on the MediFlow app or at reception.')}",
        *([f"LOCATION:{_escape(address)}"] if address else []),
        f"STATUS:{'CANCELLED' if cancelled else 'CONFIRMED'}",
    ]
    for before in ("-P1D", "-PT2H"):
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Doctor's appointment",
                  f"TRIGGER:{before}", "END:VALARM"]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"
