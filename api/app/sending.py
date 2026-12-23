"""When it is polite to send a message, in the practice's own time."""

from datetime import datetime
from zoneinfo import ZoneInfo

from .config import get_settings

# From the first hour until just before the second.
MESSAGES = (8, 18)
OFFERS = (7, 20)


def within(now: datetime, first: int, last: int) -> bool:
    return first <= now.astimezone(ZoneInfo(get_settings().practice_timezone)).hour < last
