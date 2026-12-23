"""Slows down guessing: passwords, sign-in codes and check-in details.

Tries are counted in the database, so the limits hold across servers and
restarts. ``check`` counts a try *before* it is judged, and saves that at once:
it stays counted when the request then fails, and several guesses sent at the
same moment can't all slip in under the limit. A try that is refused isn't
kept, so trying again while waiting never makes the wait longer.

A whole practice usually shares one internet address, so limits for one account
are tight and limits for an address are loose.
"""

import hashlib
import hmac
import math
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address, ip_network
from typing import NamedTuple

from fastapi import HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Attempt

QUARTER = timedelta(minutes=15)
DAY = timedelta(days=1)
# How long an address someone signed in from is remembered as theirs.
KNOWN_FOR = timedelta(days=30)
KNOWN = "known:"

WRONG = "Too many wrong tries. Please wait {wait} and try again."
CODES = ("Several codes were already asked for with this number. Please use the newest code, "
         "or wait {wait} before asking for another.")
CHECK_IN = "Too many tries. Please go to reception, or wait {wait} and try again."
LINK = "Too many tries. Please wait {wait} and try again, or phone the practice."


def clock() -> datetime:
    return datetime.now(timezone.utc)


class Limit(NamedTuple):
    key: str
    most: int
    per: timedelta


class Tries(NamedTuple):
    """The tries just counted, by key."""

    ids: dict[str, int]

    def give_back(self, db: Session, *keys: str) -> None:
        """These turned out not to be wrong tries. Without keys: none of them were."""
        ids = [i for k, i in self.ids.items() if not keys or k in keys]
        _delete(db, Attempt.id.in_(ids))


def key(what: str, *who: str) -> str:
    """Emails and phone numbers are kept as a fingerprint, not as they are."""
    secret = get_settings().jwt_secret.encode()
    text = "\n".join(w.strip().lower() for w in who).encode(errors="replace")
    return f"{what}:{hmac.new(secret, text, hashlib.sha256).hexdigest()}"


def _delete(db: Session, *where) -> int:
    n = db.execute(delete(Attempt).where(*where).execution_options(synchronize_session=False)).rowcount
    db.commit()
    return n


def _in_words(wait: timedelta) -> str:
    minutes = math.ceil(wait.total_seconds() / 60)
    if minutes <= 1:
        return "a minute"
    if minutes <= 90:
        return f"{minutes} minutes"
    return f"about {round(minutes / 60)} hours"


def check(db: Session, *limits: Limit, message: str = WRONG) -> Tries:
    """Count one try against every limit, or refuse it with 429 if any is used up.

    This commits, so call it before changing anything else in the session.
    """
    now = clock()
    rows = {k: Attempt(key=k, at=now) for k in dict.fromkeys(x.key for x in limits)}
    db.add_all(rows.values())
    db.commit()
    tries = Tries({k: r.id for k, r in rows.items()})
    wait = timedelta(0)
    for x in limits:
        times = db.scalars(select(Attempt.at).where(Attempt.key == x.key, Attempt.at > now - x.per)
                           .order_by(Attempt.at.desc()).limit(x.most + 1)).all()
        if len(times) > x.most:
            wait = max(wait, times[-1] + x.per - now)
    db.commit()  # lets go of the connection while the password or code is checked
    if wait:
        tries.give_back(db)
        raise HTTPException(429, message.format(wait=_in_words(wait)),
                            headers={"Retry-After": str(math.ceil(wait.total_seconds()))})
    return tries


def clear(db: Session, *keys: str) -> None:
    _delete(db, Attempt.key.in_(keys))


def tidy_attempts(db: Session, now: datetime) -> int:
    """Forget tries once no limit looks back that far."""
    is_known = Attempt.key.startswith(KNOWN)
    return _delete(db, (is_known & (Attempt.at <= now - KNOWN_FOR)) | (~is_known & (Attempt.at <= now - DAY)))


# --- where a request comes from ----------------------------------------------------


def _address(text: str) -> str | None:
    text = text.strip()
    if text.startswith("["):  # [IPv6]:port
        text = text[1:].partition("]")[0]
    elif text.count(":") == 1:  # IPv4:port
        text = text.partition(":")[0]
    try:
        ip = ip_address(text)
    except ValueError:
        return None
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        # One home or office gets a whole /64, so count that as one address.
        return str(ip_network((int(ip), 64), strict=False))
    return str(ip)


def address(request: Request) -> str:
    """The visitor's internet address. X-Forwarded-For is only believed when
    TRUSTED_PROXIES says how many proxies add to it: anyone can send that header."""
    proxies = get_settings().trusted_proxies
    if proxies > 0:
        # Each proxy adds the address it was called from at the end.
        parts = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
        found = _address(parts[-proxies]) if len(parts) >= proxies else None
        if found:
            return found
    host = request.client.host if request.client else "unknown"
    return _address(host) or host


# --- the limits --------------------------------------------------------------------


class StaffSignIn:
    """Five wrong tries for an account and fifty for an address, in 15 minutes.

    An address the account signed in from before has five tries of its own.
    Otherwise someone elsewhere could keep reception locked out all day by
    typing their email with wrong passwords.
    """

    def __init__(self, db: Session, email: str, request: Request):
        self.db, place = db, address(request)
        self.known = KNOWN + key("staff", email, place)
        is_known = db.scalar(select(Attempt.id).where(
            Attempt.key == self.known, Attempt.at > clock() - KNOWN_FOR).limit(1))
        self.account = key("staff", email, place) if is_known else key("staff", email)
        self.place = key("staff-address", place)
        self.tries = check(db, Limit(self.account, 5, QUARTER), Limit(self.place, 50, QUARTER))

    def not_a_guess(self) -> None:
        self.tries.give_back(self.db)

    def succeeded(self) -> None:
        clear(self.db, self.account, self.known)
        self.tries.give_back(self.db, self.place)
        self.db.add(Attempt(key=self.known, at=clock()))
        self.db.commit()


def ask_for_code(db: Session, what: str, mobile: str, request: Request) -> None:
    """Every code asked for counts, whether or not the number is a patient's."""
    number = key(f"{what}-code", mobile)
    place = address(request)
    # Ten a day from one place, so that a stranger can't use up the owner's codes.
    # Forty from everywhere, so that nobody's phone is flooded.
    check(db, Limit(number, 3, QUARTER), Limit(number, 40, DAY),
          Limit(key(f"{what}-code-from", mobile, place), 10, DAY),
          Limit(key("code-address", place), 60, QUARTER), message=CODES)


class CodeTry:
    """On top of the five tries each code has: asking for new codes gives no
    more than 15 tries in 15 minutes, and tries at the same moment all count."""

    def __init__(self, db: Session, what: str, mobile: str, request: Request):
        self.db, self.number = db, key(f"{what}-try", mobile)
        self.place = key("code-try-address", address(request))
        self.tries = check(db, Limit(self.number, 15, QUARTER), Limit(self.place, 60, QUARTER))

    def succeeded(self) -> None:
        clear(self.db, self.number)
        self.tries.give_back(self.db, self.place)


def check_in(db: Session, request: Request) -> Tries:
    return check(db, Limit(key("check-in", address(request)), 10, timedelta(minutes=5)), message=CHECK_IN)


def open_link(db: Session, request: Request) -> Tries:
    return check(db, Limit(key("link", address(request)), 60, QUARTER), message=LINK)


def register(db: Session, request: Request) -> None:
    check(db, Limit(key("register", address(request)), 60, QUARTER), message=LINK)
