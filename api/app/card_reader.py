"""Read the scheme, plan, member number and dependant code off a medical aid card.

The card photo goes to Claude (Anthropic's API) with structured output, so
the answer always comes back in the same shape. What it reads only fills in
the form: a person checks it and presses Save before anything changes.

Privacy (POPIA): the card photo leaves the practice's server for Anthropic.
Mention it in the practice's privacy notice, or set CARD_READER=off.
"""

import base64
import logging
import re

import anthropic
from pydantic import BaseModel

from .config import get_settings
from .schemas import CardDetailsOut

log = logging.getLogger(__name__)
NOT_SET_UP = "Reading cards automatically isn't set up yet (no Anthropic API key)."

MODEL = "claude-opus-5-5"

# Kept in step with web/lib/options.ts and mobile/src/options.ts so the
# scheme Claude returns matches a button in the form.
KNOWN_SCHEMES = [
    "Discovery Health", "Bonitas", "Momentum Health", "GEMS", "Medshield", "Bestmed", "Fedhealth",
    "Medihelp", "Polmed", "Profmed", "Sizwe Hosmed", "KeyHealth", "CompCare", "Bankmed", "LA Health",
]

SYSTEM = f"""You read South African medical aid membership cards for a GP practice's front desk.
You are given one photo of a card (front or back). Report only what is printed on it.

- is_medical_aid_card: false if the image is not a medical aid card (an ID book, a bank card, a blurry photo
  you can't read). Then leave every other field null.
- medical_aid_scheme: the scheme (fund) name. If it is one of these, use exactly this spelling:
  {", ".join(KNOWN_SCHEMES)}.
  Government Employees Medical Scheme is "GEMS". Otherwise give the name as printed. The administrator
  (e.g. "Medscheme") is not the scheme unless it is the only name on the card.
- medical_aid_plan: the plan or option (e.g. "Classic Saver", "BonEssential", "Emerald"), as printed.
- medical_aid_number: the membership number exactly as printed, without spaces. Not a card serial number,
  phone number or practice number.
- dependant_code: the dependant code for the person named on the card, as two digits ("00" main member,
  "01" spouse, "02" and up for children). Null if not printed.
- member_name: the name printed on the card.

Never guess. If a field is missing, cut off or unreadable, return null for it."""


class _Card(BaseModel):
    is_medical_aid_card: bool
    medical_aid_scheme: str | None
    medical_aid_plan: str | None
    medical_aid_number: str | None
    dependant_code: str | None
    member_name: str | None


class CardReaderUnavailable(Exception):
    """Reading is off or not set up, or the service could not be reached."""


def _normalise(card: _Card) -> CardDetailsOut:
    scheme = (card.medical_aid_scheme or "").strip() or None
    if scheme:
        match = next((k for k in KNOWN_SCHEMES if k.lower() == scheme.lower()), None)
        scheme = match or scheme
    number = re.sub(r"\s+", "", card.medical_aid_number or "") or None
    dep = (card.dependant_code or "").strip()
    dep = dep.zfill(2) if dep.isdigit() and len(dep) <= 2 else None
    return CardDetailsOut(
        medical_aid_scheme=scheme,
        medical_aid_plan=(card.medical_aid_plan or "").strip() or None,
        medical_aid_number=number[:50] if number else None,
        dependant_code=dep,
        member_name=(card.member_name or "").strip() or None,
    )


def _client() -> anthropic.Anthropic:
    key = get_settings().anthropic_api_key
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def read_card(data: bytes, content_type: str) -> CardDetailsOut | None:
    """Returns the card details, or None if the photo isn't a readable medical aid card.
    Raises CardReaderUnavailable if reading is off or Claude can't be reached."""
    if get_settings().card_reader != "claude":
        raise CardReaderUnavailable("Reading cards automatically is turned off.")
    b64 = base64.standard_b64encode(data).decode()
    if content_type == "application/pdf":
        block = {"type": "document", "source": {"type": "base64", "media_type": content_type, "data": b64}}
    else:
        block = {"type": "image", "source": {"type": "base64", "media_type": content_type, "data": b64}}
    try:
        response = _client().beta.messages.parse(
            model=MODEL,
            max_tokens=4000,
            # A short extraction: low effort keeps it quick at the front desk.
            output_config={"effort": "low"},
            # If the model declines, the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM,
            messages=[{"role": "user", "content": [block, {"type": "text", "text": "Read this card."}]}],
            output_format=_Card,
            timeout=60,
        )
    except anthropic.AuthenticationError:
        raise CardReaderUnavailable(NOT_SET_UP)
    except (anthropic.APIStatusError, anthropic.APIConnectionError) as e:
        log.warning("Card reader failed: %s", e)
        raise CardReaderUnavailable("The card reader couldn't be reached just now.")
    except TypeError as e:
        # The SDK raises this when it finds no credentials at all.
        if "api_key" in str(e) or "auth" in str(e).lower():
            raise CardReaderUnavailable(NOT_SET_UP)
        raise
    if response.stop_reason in ("refusal", "max_tokens") or response.parsed_output is None:
        return None
    card = response.parsed_output
    if not card.is_medical_aid_card:
        return None
    return _normalise(card)
