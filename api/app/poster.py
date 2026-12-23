"""The check-in poster at reception: a QR code that opens the patient website."""

import hashlib
import hmac

from .config import get_settings


def practice_code(practice_id: str) -> str:
    """Shows that a scan came from this practice's poster. It opens nothing by itself:
    the patient must still be signed in."""
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, f"checkin:{practice_id}".encode(), hashlib.sha256).hexdigest()[:12].upper()


def poster_url(practice_id: str) -> str:
    return f"{get_settings().public_web_url.rstrip('/')}/portal?checkin={practice_code(practice_id)}"
