# ruff: noqa: E501  (the word lists are easier to check when a pattern stays on one line)
"""The automatic reply: fixed rules and the practice's own details, no AI.

``answer`` looks for, in this order:

1. words that may mean an emergency: the fixed emergency text, and staff are told at once
2. symptoms, or asking what to take: never advice, only a booking and a nurse
3. routine questions, answered from what the practice has filled in
4. anything else: a person answers

When a phrase might be an emergency it counts as one. A false alarm costs a nurse a
minute; a missed one can cost a life. Anything the practice hasn't filled in goes to a
person too, so nothing is ever made up.

The phone numbers in EMERGENCY and HELPLINE were checked on 22 December 2026 against
westerncape.gov.za (112, 10177) and sadag.org (0800 567 567, open 24 hours).
"""

import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Patient, PatientResult, Practice, Role, StaffUser, Tariff
from .scheduling import days_off, local_day, open_slots
from .services import local_when

EMERGENCY = (
    "If this is an emergency, call 112 from a cellphone or 10177 for an ambulance now, or go to the nearest "
    "emergency unit. This chat isn't watched all the time."
)
HELPLINE = "You can also phone the SADAG suicide crisis helpline on 0800 567 567, any time."
HANDED_OVER = "I've passed this to the practice. They'll answer during working hours."
NO_ADVICE = (
    "I can't give medical advice, but a nurse or doctor at the practice can. You can also book a visit to see "
    "the doctor. If it gets worse or you're worried, call 112 from a cellphone or 10177 for an ambulance, or go "
    "to the nearest emergency unit."
)
MEDICAL = "results_or_medical"
FREE_TIMES_DAYS = 14
LONG = 30  # words


@dataclass(frozen=True)
class Answer:
    # Empty when there is nothing to say, e.g. after "thank you".
    body: str
    # The screen its button opens: book, visits, statement, results or repeats. "emergency" is an alert.
    action: str | None = None
    # A person must still answer.
    handover: bool = False
    # What the question was about, when that is clear.
    topic: str | None = None
    urgent: bool = False


# --- reading the message -----------------------------------------------------------

# Real words that are one letter away from a word we look for.
NOT_TYPOS = set(
    """
    barking beard board bound breadth breeding camps cancel cancer change changed changes charge charged
    charger cheap cheat chess chest chose close closed closes closing coats couch crates crest dates doing
    dough dwelling eight fear fewer fight fizzy found gates great greet hatch heard heart hearty heat
    hitching hosts infected infection injected injection lease lever light losing marking match might minus
    mound never night noise paint patch pens pitching plots poise posts pound price pride prize rapes rapid
    rated repeal rices right rough round schema scrip selling sever shirt shoot short shots sight smelling
    smoke sound spelling spoke sport spots stake stoke stone store strike stripe stroke table theme there
    these think three tight tough tramps treat watch wheat where witching would wound
    """.split()
)


def _one_typo_apart(a: str, b: str) -> bool:
    """One letter wrong, missing, added, or two swapped."""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    x, y = a[i:], b[i:]
    return x[1:] == y[1:] or x[1:] == y or x == y[1:] or (x[:2] == y[:2][::-1] and x[2:] == y[2:])


@dataclass
class Text:
    """The message in plain lower-case words, whatever the punctuation or typing."""

    joined: str
    words: list[str] = field(default_factory=list)

    @classmethod
    def read(cls, raw: str) -> "Text":
        t = unicodedata.normalize("NFKD", raw.lower())
        t = "".join(ch for ch in t if not unicodedata.combining(ch) and unicodedata.category(ch) != "Cf")
        t = re.sub(r"['’‘`´]", "", t)
        t = re.sub(r"[^a-z0-9]+", " ", t).strip()
        t = re.sub(r"([a-z])\1{2,}", r"\1", t)  # "heeeelp"
        for pattern, plain in (
            (r"\b(can not|cannot|can t|cnt|couldnt|could not|unable to)\b", "cant"),
            (r"\b(do not|don t|dnt|dont|doesnt|does not|didnt|did not)\b", "dont"),
            (r"\b(will not|won t)\b", "wont"),
            (r"\b(my|him|her|your|them) (self|selves)\b", r"\1self"),
            (r"\bmiself\b", "myself"),
            (r"\b(chest|heart)(pains?|ache)\b", r"\1 pain"),
            (r"\bover dos(e|ed|ing)\b", r"overdos\1"),
            (r"\bx ray", "xray"),
        ):
            t = re.sub(pattern, plain, t)
        return cls(t, t.split())

    def where(self, options: Iterable[str]) -> list[int]:
        """The places where one of these words stands. Words of five or more letters
        may have a typo, and a trailing * takes any ending."""
        exact = {o for o in options if not o.endswith("*")}
        starts = tuple(o[:-1] for o in options if o.endswith("*"))
        close = [o for o in exact if len(o) >= 5]
        return [
            i
            for i, w in enumerate(self.words)
            if w in exact
            or (starts and w.startswith(starts))
            or (len(w) >= 4 and w not in NOT_TYPOS and any(_one_typo_apart(w, o) for o in close))
        ]

    def has(self, *options: str) -> bool:
        return bool(self.where(options))

    def near(self, a: Iterable[str], b: Iterable[str], within: int = 12) -> bool:
        """A word from each list, close together, in any order."""
        there = self.where(b)
        return any(i != j and abs(i - j) <= within for i in self.where(a) for j in there)

    def says(self, *patterns: str) -> bool:
        return any(re.search(rf"\b(?:{p})\b", self.joined) for p in patterns)

    def only(self, *options: str) -> bool:
        return bool(self.words) and len(self.where(options)) == len(self.words)


# --- emergencies ---------------------------------------------------------------------

HURTS = (
    *("pain*", "pian", "hurt*", "sore", "ache", "aches", "aching", "tight", "tightness", "tightening"),
    *("pressure", "heavy", "heaviness", "burning", "burns", "squeezing", "crushing", "stabbing", "attack"),
)
PERSON = r"(?:he|she|him|her|baby|child|kid|son|daughter|husband|wife|mother|father|mom|mum|dad|gogo|granny|oupa|ouma)"
SELF = r"(?:myself|himself|herself|themselves|themself|yourself)"

SELF_HARM = (
    rf"kil\w* (?:\w+ )?{SELF}",
    r"kill me",
    rf"(?:hurt|harm|cut|injur|hang|shoot|poison)\w* (?:\w+ )?{SELF}",
    r"self ?harm\w*",
    r"suicid\w*",
    r"selfmoord",
    r"unalive",
    r"(?:end|ending|take|taking|took) (?:my|his|her|their|your) (?:own )?li(?:fe|ves)",
    r"end(?:ing)? it all",
    r"(?:want|wants|wanted|wanna|going|ready|rather|hoping|wish) (?:to )?(?:die|be dead)",
    r"wish (?:i|he|she) (?:was|were|wasnt|werent) (?:dead|alive|here|born)",
    r"better off (?:dead|without me)",
    r"dont (?:\w+ )?(?:want|wanna) (?:to )?(?:live|be alive|be here|exist|wake up|go on)",
    r"(?:no|any|without) (?:reason|point|will) (?:to|in|of) (?:live|living|life|go on|going on)",
    r"cant (?:go on|do this any ?more|take it any ?more)",
    r"(?:isnt|not|aint) worth living",
    r"(?:cut|slit|slash\w*|cutting) (?:my|his|her|their) (?:own )?(?:wrists?|arms?|throat)",
    r"(?:nobody|no one|noone|everyone) (?:would|will|wouldnt|wont) (?:\w+ )?(?:miss|notice|care)",
    r"life (?:is|feels|seems) (?:\w+ )?(?:pointless|meaningless|hopeless|over)|feel\w* (?:\w+ )?hopeless",
    r"disappear forever|cant cope(?: anymore)?|goodbye forever",
)
EMERGENCY_WORDS = (
    *("stroke", "strokes", "beroerte", "unconscious", "unconsc*", "unresponsive", "bewusteloos", "overdose"),
    *(
        "overdosed",
        "overdosing",
        "seizure",
        "seizures",
        "seizur*",
        "convuls*",
        "poison*",
        "poisoned",
        "ambulance",
    ),
    *("haemorrhag*", "hemorrhag*", "anaphyla*", "choking", "collapsed", "electrocut*", "drowned", "drowning"),
    *("stabbed", "gunshot", "gasping", "paralysed", "paralyzed", "meningitis", "miscarr*", "raped", "rape"),
    *("dying", "hartaanval", "noodgeval", "10177", "911"),
    *("borspyn*", "stuip*", "selfmoord*", "ambulans*", "vergiftig*", "oordosis"),
)
EMERGENCY_PHRASES = (
    r"(?:heart|asthma|epilep\w*) (?:attack|stopped)",
    r"faint(?:ed|s|ing)?",
    r"(?:pass|passed|passing|black|blacked|blacking) out",
    r"(?:wont|cant|not|isnt|hard to) (?:\w+ )?wak(?:e|ing)",
    rf"{PERSON} (?:\w+ )?(?:is )?not (?:responding|moving)",
    r"(?:stopped|not) (?:moving|responding|feeling the baby)",
    r"(?:turn\w*|going|gone|went|lips?|face) (?:\w+ )?blue|blue lips",
    r"(?:having|had|has|getting|got) (?:an? |another )?(?:epileptic )?fits?",
    r"(?:losing|lots? of|so much|too much|full of|pool of) blood(?! tests?| results?| pressure)",
    r"blood (?:is )?(?:everywhere|pouring|gushing)",
    r"(?:cough|vomit|throw|spit|spew)\w* (?:up )?(?:\w+ )?blood",
    r"blood in (?:\w+ )?(?:vomit|sick)",
    r"slur\w*",
    r"(?:face|mouth|smile) (?:\w+ ){0,2}droop\w*|droop\w* (?:\w+ )?(?:face|mouth)",
    r"numb\w* (?:\w+ ){0,3}(?:side|arm|face)|(?:side|arm|face) (?:\w+ ){0,3}numb",
    r"(?:face|tongue|lips?|throat|airway) (?:\w+ ){0,2}(?:swell\w*|swollen|clos\w*)",
    r"swollen (?:face|tongue|lips?|throat)",
    r"allergic reaction",
    r"swallowed",
    r"(?:drank|drunk|drink\w*) (?:\w+ )?(?:bleach|jik|petrol|paraffin|acid|chemical\w*|detergent|cleaner|poison)",
    r"(?:took|taken|ate|drank) (?:\w+ )?(?:all|whole|too many|a lot|lots|a handful|a bottle|\d\d+)"
    r" (?:\w+ ){0,3}(?:pills?|tablets?|medicine|meds|panados?)",
    r"too many (?:\w+ )?(?:pills?|tablets?)",
    r"(?:snake|bitten by|bit by) (?:an? )?(?:bite|bit|snake|spider|scorpion|dog)",
    r"(?:hit|knocked|run over|knocked down) by (?:an? )?(?:car|taxi|truck|bus|bike)",
    r"(?:car|taxi|bike|motorbike) (?:accident|crash)",
    r"(?:been|got|was|were) (?:shot|stabbed|attacked|assaulted)",
    r"(?:severe\w*|bad\w*|serious\w*) (?:burn\w*|bleeding|injur\w*|asthma|allerg\w*)",
    r"(?:head injury|hit (?:my|his|her) head)",
    r"(?:worst|sudden) headache|(?:severe|extreme|unbearable|terrible|excruciating|worst) (?:\w+ )?pains?",
    r"(?:had|having|has|like|a) (?:a )?stoke|stoke symptoms?",
    r"side of (?:\w+ )?face|face (?:\w+ )?dropp\w*|cant (?:feel|move|lift) (?:my|his|her)|cant (?:swallow|speak|talk|see)",
    r"bleed\w* (?:from|out)(?: \w+)? (?:head|ears?|eyes?|neck|mouth)|low blood sugar|(?:very |so |suddenly )confused",
    r"boiling|scald\w*|burnt|electric shock|gun ?shots?|epileptic|snake ?bit\w*",
    r"(?:broke|broken|fractured|dislocated) (?:my|his|her|a|an) (?:\w+ )?"
    r"(?:leg|arm|hip|neck|back|ribs?|ankle|wrist|skull|jaw|bone|shoulder|knee|elbow|collarbone)",
    r"in labou?r|labou?r pains?|waters? (?:has |have |just )?(?:broke\w*|burst)",
    r"baby (?:\w+ ){0,2}(?:not|stopped) (?:moving|kicking)",
    r"emergency(?! contact)",
    rf"{PERSON} (?:is|looks|has gone) (?:\w+ )?blue",
    # Afrikaans
    r"(?:kan|kry|haal) nie (?:\w+ )?asem\w*|sukkel (?:\w+ ){0,3}asem\w*",
    r"(?:hou|wil) nie op (?:\w+ )?bloei\w*",
    r"(?:baba|kind|hy|sy|pa|ma|oupa|ouma|man|vrou|lippe) (?:\w+ ){0,2}(?:blou|flou)",
    r"flou (?:geval|geword)|val flou",
    r"(?:wil|wens) (?:\w+ ){0,3}nie (?:meer )?(?:lewe|leef|hier wees)",
    r"(?:myself|homself|haarself) (?:\w+ )?(?:doodmaak|dood maak|seermaak|seer maak|sny)|wil (?:ek )?doodgaan",
    r"(?:gif|bleikmiddel|paraffien|te veel pille) (?:\w+ )?(?:gedrink|gesluk|gevat)|(?:drink|sluk) gif",
    r"(?:gesig|arm|been|kant) (?:\w+ ){0,2}lam",
)
BREATHING = ("breath*", "breathe", "breathing", "breth*")
BREATHING_BADLY = (
    *(
        "cant",
        "cnat",
        "not",
        "isnt",
        "stopped",
        "stops",
        "trouble",
        "struggl*",
        "struggling",
        "battl*",
        "short",
    ),
    *(
        "shortness",
        "difficult*",
        "difficulty",
        "hard",
        "harder",
        "barely",
        "hardly",
        "problem*",
        "losing",
        "lost",
    ),
    *("out", "fast", "catch", "dont", "wont", "unable", "heavily", "painful"),
)
BLEEDING_BADLY = (
    *("heavily", "heavy", "lot", "alot", "lots", "badly", "stop", "stopping", "stopped", "much", "profuse*"),
    *("severe*", "nonstop", "everywhere", "pouring", "gushing", "pregnant", "constantly", "uncontroll*"),
)


def _self_harm(t: Text) -> bool:
    return t.says(*SELF_HARM) or t.has("suicide", "suicidal")


def _emergency(t: Text) -> bool:
    return (
        t.has(*EMERGENCY_WORDS)
        or t.says(*EMERGENCY_PHRASES)
        or t.near(("chest", "heart"), HURTS)
        or t.near(("bors", "hart"), ("pyn*", "seer", "druk", "styf", "brand", "knyp*", "swaar"), within=6)
        or t.near(("bloei*",), ("baie", "erg", "swaar", "aanhoudend", "swanger", "heeltyd"), within=6)
        or t.near(BREATHING, BREATHING_BADLY, within=6)
        or t.near(("bleeding", "bleed", "bleeds", "nosebleed"), BLEEDING_BADLY)
        or t.near(("blood",), ("stop", "stopping", "nonstop"), within=4)
        or (t.has("help", "sos") and t.only("help", "sos", "me", "us", "please", "pls", "now"))
        # "I need an urgent appointment" is a booking; "please, it's urgent" could be anything.
        or (t.has("urgent", "urgently") and not _routine(t))
        or _self_harm(t)
    )


def is_emergency(text: str) -> bool:
    return _emergency(Text.read(text))


# --- symptoms and medicine ---------------------------------------------------------------

SYMPTOMS = (
    *("pain", "pains", "painful", "sore", "ache", "aches", "aching", "hurt", "hurts", "hurting", "headache"),
    *(
        "headaches",
        "earache",
        "toothache",
        "fever",
        "feverish",
        "vomit*",
        "vomiting",
        "diarrhoea",
        "diarrhea",
    ),
    *("nausea*", "nauseous", "rash", "coughing", "dizzy", "dizziness", "swollen", "swelling", "infected"),
    *(
        "infection",
        "bleeding",
        "itchy",
        "itching",
        "wheezing",
        "unwell",
        "lump",
        "numb",
        "cramps",
        "cramping",
    ),
    *("palpitations", "discharge", "constipated", "blister*", "bruis*", "ill", "wound", "pregnant"),
)
SYMPTOM_PHRASES = (
    r"(?:feel|feels|feeling|felt|am|im|is|been|very|so) (?:\w+ )?(?:sick|weak|faint|hot|shaky|depressed|anxious|tired)",
    r"throwing up|cant (?:sleep|eat|walk|keep)|high temperature|panic attack|period (?:is )?late",
    r"side ?effects?|blood (?:in|on) (?:my|his|her|the)",
)
# Only a symptom when the message has no routine question in it.
CONDITIONS = (
    *("flu", "cold", "cough", "heartburn", "asthma", "migraine", "acne", "allergy", "allergies", "allergic"),
    *(
        "cancer",
        "eczema",
        "sinus",
        "tonsillitis",
        "bronchitis",
        "depression",
        "anxiety",
        "burn",
        "bite",
        "sick",
    ),
)
ADVICE = (
    r"what (?:should|can|must|do|shall|could) (?:i|we|he|she|you) (?:take|use|drink|give|eat|put|recommend)",
    r"what (?:should|must) (?:i|we|he|she) do",
    r"(?:can|should|must|may|could|do) (?:i|we|he|she) (?:still |also |just )?(?:take|stop taking|give|drink|mix"
    r"|increase|double|skip)(?! (?:\w+ )?(?:appointment|slot|booking|time|child|son|daughter|bus|taxi))",
    r"how (?:many|much|often) (?:\w+ ){0,3}(?:should|must|can|do) (?:i|we|he|she) (?:take|drink|give|use)",
    r"is it (?:safe|normal|serious|dangerous|okay to take|ok to take)",
    r"dosage|what dose|which (?:medicine|tablets?|pills?)",
)
MEDICINE = (
    *("tablet", "tablets", "pill", "pills", "medicine", "medicines", "medication", "meds", "inhaler"),
    *("antibiotic", "antibiotics", "syrup", "ointment", "insulin", "panado", "ibuprofen", "injection"),
)
RUNNING_OUT = (
    *("more", "need", "order", "collect", "finished", "finish", "out", "running", "low", "chronic", "renew"),
    *("again", "refill"),
)


# --- routine questions -------------------------------------------------------------------

DAYS = (
    *("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "mondays", "tuesdays"),
    *(
        "wednesdays",
        "thursdays",
        "fridays",
        "saturdays",
        "sundays",
        "weekend",
        "weekends",
        "holiday",
        "holidays",
    ),
    *("christmas", "today", "tomorrow", "now", "late", "early", "lunch"),
)
VISIT = ("appointment", "appointments", "booking", "bookings", "visit", "slot", "consultation")


def _wants_results(t: Text) -> bool:
    return t.has("result", "results") or t.says(
        r"(?:tests?|bloods?|lab|xray|scan|smear) (?:\w+ ){0,3}(?:back|ready|in yet|came)"
    )


def _wants_repeat(t: Text) -> bool:
    return t.has("repeat", "repeats", "refill", "script", "scripts", "prescription", "prescriptions") or (
        t.near(MEDICINE, RUNNING_OUT)
    )


def _wants_visits(t: Text) -> bool:
    return (
        t.has("reschedule", "rescheduling", "postpone")
        or t.near(("move", "moving", "change", "shift", "cancel", "cancelling", "canceling"), VISIT)
        or t.only("cancel", "please", "pls", "i", "want", "to", "it")
        or t.says(
            r"(?:when|what (?:time|day|date)) (?:is|are|was) (?:\w+ )?(?:my|our|his|her) (?!results?|tests?|script)"
        )
        or t.says(r"(?:my|our) (?:next|upcoming) (?:appointment|booking|visit)")
    )


def _wants_free_times(t: Text) -> bool:
    return (
        t.has("earliest", "soonest", "availability")
        or t.near(("next", "first", "free", "any"), ("available", "appointment", "slot", "times", "gap"), 3)
        or t.has("available")
        or t.says(
            r"(?:when|how soon) can (?:i|we|he|she) (?:see|come|get|be seen)|(?:open )?slots|open times?|openings"
        )
        or t.says(r"(?:doctor|dr|dr \w+) (?:in|there|work|works|working) (?:\w+ )?\w+")
    )


def _wants_booking(t: Text) -> bool:
    return t.has("book", "appointment", "appointments", "booking") or t.says(
        r"(?:see|visit) (?:the |a |dr |my )(?:doctor|dr|\w+)"
    )


def _owes(t: Text) -> bool:
    return t.has("balance", "owe", "owed", "owing", "outstanding", "statement") or t.says(
        r"(?:my|our) (?:account|bill)"
    )


def _money_for_a_person(t: Text) -> bool:
    return t.has(
        *("pay", "paying", "paid", "payment", "payments", "invoice", "invoices", "refund", "claim", "claims"),
        *("scheme", "eft", "receipt", "debit", "discount", "overdue"),
    ) or t.says(r"medical aids?|bank details|bill")


def _wants_prices(t: Text) -> bool:
    return t.has(
        *("price", "prices", "pricing", "cost", "costs", "fee", "fees", "tariff", "tariffs", "rates"),
        *("charge", "charges", "expensive"),
    ) or t.says(r"how much")


def _wants_hours(t: Text) -> bool:
    if t.says(r"(?:open|close) (?:\w+ )?(?:file|account)|close (?:to|by)"):
        return False
    return (
        t.has("hours", "opening")
        or (
            t.has("open", "opens", "close", "closes", "closed", "closing")
            and (
                t.says(r"what time|when|until|till|are you|do you|is the|you")
                or t.has(*DAYS)
                or len(t.words) <= 3
            )
        )
        or (t.near(("work", "working", "there"), DAYS, 4) and not t.has("doctor", "dr"))
    )


def _wants_directions(t: Text) -> bool:
    if t.says(r"(?:change|update|new|my|email|mail) (?:\w+ )?(?:address|adress)|email"):
        return False
    return t.has("directions", "direction", "located", "location", "address", "parking") or t.says(
        r"where (?:are|r) (?:you|u)|where (?:is|s) (?:the |your )?(?:practice|clinic|surgery|rooms?|office|doctors?)",
        r"how (?:do|can|would) (?:i|we) (?:get|find) (?:there|to|you)|find you",
    )


def _coming_late(t: Text) -> bool:
    return t.says(r"(?:running|be|bit|coming|arrive) late|cant (?:make|come|get there|attend)")


def _wants_a_person(t: Text) -> bool:
    return t.says(
        r"(?:phone|call|ring|contact) (?:me|us)(?: back)?|call back",
        r"(?:speak|talk|chat) (?:to|with) (?:\w+ )?(?:someone|somebody|person|human|reception\w*|nurse|doctor|manager)",
        r"real person|human",
    )


UNHAPPY = (
    *(
        "wrong",
        "mistake",
        "incorrect",
        "complain",
        "complaint",
        "rude",
        "unhappy",
        "disappointed",
        "disgusted",
    ),
    *("twice", "error", "unacceptable"),
)
GREETINGS = (
    *(
        "hi",
        "hello",
        "hallo",
        "hey",
        "good",
        "morning",
        "afternoon",
        "evening",
        "day",
        "goeie",
        "more",
        "dag",
    ),
    *("molo", "sawubona", "dumela", "there", "doctor", "dr", "please", "help"),
)
THANKS = (
    *(
        "thank",
        "thanks",
        "thx",
        "tx",
        "you",
        "u",
        "so",
        "very",
        "much",
        "ok",
        "okay",
        "great",
        "perfect",
        "dankie",
    ),
    *(
        "baie",
        "cool",
        "noted",
        "will",
        "do",
        "bye",
        "enkosi",
        "ngiyabonga",
        "alright",
        "good",
        "for",
        "the",
        "help",
    ),
    *("your", "lovely", "that", "is", "thats", "fine", "got", "it"),
)


# --- answers from the practice's own details ------------------------------------------------


def _pass_on(topic: str | None) -> Answer:
    return Answer(HANDED_OVER, handover=True, topic=topic)


def _today():
    return local_day(datetime.now(timezone.utc))


def _hours(db: Session, patient: Patient) -> Answer:
    practice = db.get(Practice, patient.practice_id)
    hours = (practice.opening_hours or "").strip()
    if not hours:
        return _pass_on("directions_hours")
    today = _today()
    closed = [
        f"{off.first_day:%a %d %b}"
        + (f" to {off.last_day:%a %d %b}" if off.last_day != off.first_day else "")
        for off in days_off(db, practice.id, None, today, today + timedelta(days=FREE_TIMES_DAYS))
        if off.practitioner_id is None
    ]
    more = f"\n\nWe're closed on these days: {', '.join(closed)}." if closed else ""
    return Answer(f"Our opening hours:\n{hours}{more}", topic="directions_hours")


def _rands(cents: int) -> str:
    return f"R {cents / 100:,.2f}".replace(",", " ")


def _fees(db: Session, patient: Patient) -> Answer:
    rows = db.scalars(
        select(Tariff)
        .where(Tariff.practice_id == patient.practice_id, Tariff.show_to_patients.is_(True))
        .order_by(Tariff.code)
    ).all()
    if not rows:
        return _pass_on("account")
    lines = "\n".join(f"{r.description}: {_rands(r.amount_cents)}" for r in rows)
    return Answer(
        f"Our prices:\n{lines}\n\nThe full cost depends on what is done at the visit. "
        "If you have a medical aid, it may pay some or all of it.",
        topic="account",
    )


def _directions(db: Session, patient: Patient) -> Answer:
    practice = db.get(Practice, patient.practice_id)
    parts = [x.strip() for x in (practice.address, practice.directions) if x and x.strip()]
    if not parts:
        return _pass_on("directions_hours")
    return Answer("How to find us:\n" + "\n".join(parts), topic="directions_hours")


def _book(db: Session, patient: Patient) -> Answer:
    return Answer(
        "You can book a visit here: choose who it is for, the doctor, the day and an open time.",
        action="book",
        topic="booking",
    )


def _visits(db: Session, patient: Patient) -> Answer:
    return Answer(
        "You can see, confirm, move and cancel your bookings under My visits. If you need help with that, "
        "write it here and the practice will answer.",
        action="visits",
        topic="booking",
    )


def _free_times(db: Session, patient: Patient) -> Answer:
    doctors = db.scalars(
        select(StaffUser)
        .where(
            StaffUser.practice_id == patient.practice_id,
            StaffUser.role == Role.doctor,
            StaffUser.is_active.is_(True),
        )
        .order_by(StaffUser.full_name)
    ).all()
    if not doctors:
        return _pass_on("booking")
    lines, today = [], _today()
    for doctor in doctors:
        free: list[datetime] = []
        for n in range(FREE_TIMES_DAYS):
            free += open_slots(db, patient.practice_id, doctor.id, today + timedelta(days=n))[: 3 - len(free)]
            if len(free) == 3:
                break
        if free:
            lines.append(f"{doctor.full_name}: {', '.join(local_when(t) for t in free)}")
    if not lines:
        return Answer(
            f"There are no open times in the next two weeks. {HANDED_OVER}", handover=True, topic="booking"
        )
    return Answer(
        "The next open times:\n" + "\n".join(lines) + "\n\nThey can fill up at any moment, so book soon.",
        action="book",
        topic="booking",
    )


def _account(db: Session, patient: Patient) -> Answer:
    """Only ever shown in the signed-in chat, never in a notification."""
    from .routers.portal import statement  # the same sum as on the patient's own screen

    s = statement(patient, db)
    body = (
        f"You have {_rands(s.balance_cents)} still to pay. You can pay at reception."
        if s.balance_cents > 0
        else "You have nothing to pay now."
    )
    if s.awaiting_medical_aid_cents > 0:
        body += f" {_rands(s.awaiting_medical_aid_cents)} is waiting for an answer from your medical aid."
    if s.to_send_medical_aid_cents > 0:
        body += f" {_rands(s.to_send_medical_aid_cents)} is to be sent to your medical aid."
    return Answer(body, action="statement", topic="account")


def _repeat(db: Session, patient: Patient) -> Answer:
    from .conversations import family_ids
    from .repeats import medicines

    if not medicines(db, set(family_ids(db, patient))):
        return _pass_on("repeat_prescription")
    return Answer(
        "You can ask for more of a medicine under Repeat prescriptions: choose the medicine, and a doctor decides. "
        "If you need something else, write it here.",
        action="repeats",
        topic="repeat_prescription",
    )


def _results(db: Session, patient: Patient) -> Answer:
    from .conversations import family_ids

    shared = db.scalar(
        select(PatientResult.id)
        .where(
            PatientResult.practice_id == patient.practice_id,
            PatientResult.patient_id.in_(family_ids(db, patient)),
            PatientResult.released_at.is_not(None),
            PatientResult.removed_at.is_(None),
        )
        .limit(1)
    )
    if shared is None:
        return _pass_on(MEDICAL)
    return Answer(
        "The results your doctor has shared are under My results. The doctor looks at every result first, so a new "
        "one can take a while to show. If the one you're waiting for isn't there, write it here.",
        action="results",
        topic=MEDICAL,
    )


def _person(db: Session, patient: Patient) -> Answer:
    return _pass_on(None)


@dataclass(frozen=True)
class Choice:
    text: str
    answer: Callable[[Session, Patient], Answer]


# The quick buttons, in the order patients see them.
CHOICES: dict[str, Choice] = {
    "hours": Choice("Opening hours", _hours),
    "fees": Choice("Prices", _fees),
    "directions": Choice("Where are you?", _directions),
    "next_times": Choice("Next open times", _free_times),
    "book": Choice("Book a visit", _book),
    "move": Choice("Change or cancel a visit", _visits),
    "account": Choice("What do I owe?", _account),
    "repeat": Choice("Repeat prescription", _repeat),
    "results": Choice("My results", _results),
    "person": Choice("Ask a person", _person),
}


def _routine(t: Text) -> list[Callable[[Session, Patient], Answer]]:
    """Every routine question in the message, so a mixed one gets all its answers."""
    found = []
    if _coming_late(t):  # reception must know, and no answer from us helps
        return [lambda db, p: _pass_on("booking")]
    if _wants_results(t):
        found.append(_results)
    if _wants_repeat(t):
        found.append(_repeat)
    if _wants_visits(t):
        found.append(_visits)
    elif not found and _wants_free_times(t):
        found.append(_free_times)
    elif not found and _wants_booking(t):
        found.append(_book)
    if not found or found == [_visits]:
        if _owes(t):
            found.append(_account)
        elif _wants_prices(t):
            found.append((lambda db, p: _pass_on(MEDICAL)) if t.has(*MEDICINE) else _fees)
        if _money_for_a_person(t) and not (
            _owes(t) and not t.has("pay", "refund", "claim", "invoice", "eft")
        ):
            found.append(lambda db, p: _pass_on("account"))
    elif _wants_prices(t) and _repeat not in found and _results not in found:
        found.append(_fees)
    if _wants_hours(t):
        found.append(_hours)
    if _wants_directions(t):
        found.append(_directions)
    if _wants_a_person(t):
        found.append(_person)
    return found


def _together(answers: list[Answer]) -> Answer:
    handover = any(a.handover for a in answers)
    parts = list(dict.fromkeys(a.body for a in answers if a.body != HANDED_OVER))
    if handover and not any(HANDED_OVER in p for p in parts):
        parts.append(HANDED_OVER)
    topics = [a.topic for a in answers if a.topic]
    private = next((x for x in topics if x in (MEDICAL, "repeat_prescription")), None)
    return Answer(
        "\n\n".join(parts),
        action=next((a.action for a in answers if a.action), None),
        handover=handover,
        topic=private or next(iter(topics), None),
    )


def answer(db: Session, patient: Patient, text: str, choice: str | None = None) -> Answer:
    """What to say to this patient. ``choice`` is the quick button they pressed."""
    t = Text.read(text)
    if _emergency(t):
        body = f"{EMERGENCY} {HELPLINE}" if _self_harm(t) else EMERGENCY
        note = (db.get(Practice, patient.practice_id).emergency_note or "").strip()
        return Answer(
            f"{body}\n\n{note}" if note else body,
            action="emergency",
            handover=True,
            topic=MEDICAL,
            urgent=True,
        )
    if choice in CHOICES:
        return CHOICES[choice].answer(db, patient)
    only_emoji = all(unicodedata.category(ch) in ("So", "Sk", "Mn", "Cf", "Zs") for ch in text)
    if only_emoji or t.only(*THANKS):
        return Answer("")
    if t.only(*GREETINGS):
        return Answer("Hello. How can we help? Choose a button, or type your question.")

    routine = _routine(t)
    ill = t.has(*SYMPTOMS) or t.says(*SYMPTOM_PHRASES, *ADVICE)
    if ill or (t.has(*CONDITIONS) and not routine and not t.says("sick note")):
        return Answer(f"{NO_ADVICE}\n\n{HANDED_OVER}", action="book", handover=True, topic=MEDICAL)
    if not routine:
        return _pass_on(None)
    found = _together([ask(db, patient) for ask in routine])
    if t.has(*UNHAPPY):  # a complaint needs a person, not a price list
        return _pass_on(found.topic)
    if len(t.words) > LONG and not found.handover:  # there is more in it than we answered
        return replace(found, body=f"{found.body}\n\n{HANDED_OVER}", handover=True)
    return found
