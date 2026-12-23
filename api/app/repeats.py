"""Repeat prescriptions: a patient asks for more of a medicine, and a doctor decides.

Repeats are counted on the prescription from the visit. Each approval uses one and
makes a new signed prescription, dated that day, by the doctor who approved it.
The new one says "Repeats: 0", so a pharmacy can't use the same repeats twice.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import audit
from .after_commit import after_commit
from .checkout import full_name, rx_line
from .followup import repeats
from .models import Consultation, ConsultationStatus, ConsultationVersion, Patient, RepeatRequest, StaffUser
from .notifications import notify_patient
from .realtime import hub
from .scheduling import local_day
from .services import reserve_patient
from .tasks import close_tasks, open_task
from .working_hours import add_working_hours

ASK_WITHIN = timedelta(days=365)
# A prescription is valid for six months.
VALID = timedelta(days=183)
ANSWER_WITHIN_HOURS = 8
SEE_YOU_FIRST = "The doctor would like to see you before repeating this medicine. Please book a visit."


@dataclass(frozen=True)
class Medicine:
    visit: Consultation
    rx: dict
    left: int
    open_request: RepeatRequest | None


def _key(name: str) -> str:
    return " ".join(name.casefold().split())


def _used(db: Session, visit_id: str, name: str) -> int:
    rows = db.scalars(
        select(RepeatRequest).where(
            RepeatRequest.consultation_id == visit_id, RepeatRequest.status == "approved"
        )
    )
    return sum(_key(r.prescription.get("medicine", "")) == _key(name) for r in rows)


def _on(c: Consultation, name: str) -> dict | None:
    return next((r for r in c.prescriptions if _key(r.get("medicine", "")) == _key(name)), None)


def _left(db: Session, c: Consultation, name: str) -> int:
    rx = _on(c, name)
    return max(0, (rx.get("repeats") or 0) - _used(db, c.id, name)) if rx else 0


def medicines(db: Session, family: set[str]) -> list[Medicine]:
    """What this family can ask for again: each person's medicines of the past year,
    from the newest visit that has them."""
    visits = db.scalars(
        select(Consultation)
        .where(
            Consultation.patient_id.in_(family),
            Consultation.status == ConsultationStatus.signed,
            Consultation.signed_at > datetime.now(timezone.utc) - ASK_WITHIN,
            Consultation.id.not_in(repeats()),
        )
        .order_by(Consultation.signed_at.desc(), Consultation.id)
    )
    asked = {
        (r.patient_id, _key(r.prescription.get("medicine", ""))): r
        for r in db.scalars(
            select(RepeatRequest).where(
                RepeatRequest.patient_id.in_(family), RepeatRequest.status == "requested"
            )
        )
    }
    found: dict[tuple[str, str], Medicine] = {}
    for c in visits:
        for rx in c.prescriptions:
            key = (c.patient_id, _key(rx.get("medicine", "")))
            if key[1] and key not in found:
                found[key] = Medicine(c, rx, _left(db, c, key[1]), asked.get(key))
    return list(found.values())


def ask(
    db: Session, patient: Patient, family: set[str], visit_id: str, medicine: str, note: str
) -> RepeatRequest:
    """One open request per medicine: asking again gives the same one. The caller commits."""
    db.flush()
    c = db.get(Consultation, visit_id)
    if c is None or c.patient_id not in family:
        raise HTTPException(404, "Medicine not found")
    reserve_patient(db, c.patient_id)
    m = next(
        (
            m
            for m in medicines(db, family)
            if m.visit.patient_id == c.patient_id and _key(m.rx["medicine"]) == _key(medicine)
        ),
        None,
    )
    if m is None:
        raise HTTPException(404, "Medicine not found")
    if m.open_request is not None:
        return m.open_request
    about = db.get(Patient, c.patient_id)
    req = RepeatRequest(
        practice_id=patient.practice_id,
        patient_id=about.id,
        requested_by_id=patient.id,
        consultation_id=m.visit.id,
        prescription=m.rx,
        note=note.strip(),
    )
    db.add(req)
    db.flush()
    open_task(
        db,
        req.practice_id,
        "repeat_request",
        f"Repeat prescription for {full_name(about)}",
        role="doctor",
        dedupe_key=f"repeat:{req.id}",
        assigned_to_id=m.visit.practitioner_id,
        due_at=add_working_hours(db, req.practice_id, datetime.now(timezone.utc), ANSWER_WITHIN_HOURS),
        patient_id=about.id,
        related=("repeat_request", req.id),
        link=f"/repeats/{req.id}",
        created_by=f"patient:{patient.id}",
    )
    _record(db, req, f"patient:{patient.id}", "create")
    return req


def _record(db: Session, req: RepeatRequest, actor: str, action: str) -> None:
    audit.record(
        db,
        practice_id=req.practice_id,
        actor=actor,
        action=action,
        entity="repeat_request",
        entity_id=req.id,
    )


def left(db: Session, req: RepeatRequest) -> int:
    return _left(db, db.get(Consultation, req.consultation_id), req.prescription["medicine"])


# Medicines that belong to an allergy group, kept in step with web/lib/allergies.ts.
ALLERGY_GROUPS = (
    (r"penicillin", r"penicillin|amoxicillin|ampicillin|augmentin|amoxiclav|cloxacillin|flucloxacillin"),
    (r"sulpha|sulfa", r"sulfa|sulpha|co-trimoxazole|bactrim|septran|cotrimoxazole"),
    (
        r"nsaid|ibuprofen",
        r"ibuprofen|diclofenac|naproxen|mefenamic|indomethacin|ketoprofen|celecoxib|meloxicam",
    ),
    (r"aspirin", r"aspirin|disprin|ecotrin"),
    (r"codeine", r"codeine|myprodol|mybulen|betapyn|syndol"),
)


def allergy_clash(medicine: str, allergies: list[str]) -> str | None:
    """The recorded allergy that this medicine clashes with."""
    for a in allergies:
        if not a.strip():
            continue
        group = next((m for name, m in ALLERGY_GROUPS if re.search(name, a, re.I)), None)
        if (group and re.search(group, medicine, re.I)) or a.strip().lower() in medicine.lower():
            return a
    return None


def warnings(db: Session, req: RepeatRequest) -> list[str]:
    c = db.get(Consultation, req.consultation_id)
    day = f"{local_day(c.signed_at):%d %b %Y}".lstrip("0")
    if _on(c, req.prescription["medicine"]) is None:
        out = [f"This medicine is no longer on the prescription of {day}. The visit was changed."]
    elif left(db, req) == 0:
        out = [f"No repeats are left on the prescription of {day}."]
    else:
        out = []
    clash = allergy_clash(req.prescription["medicine"], db.get(Patient, req.patient_id).allergies or [])
    if clash:
        out.insert(0, f"The patient is allergic to {clash}.")
    if datetime.now(timezone.utc) - c.signed_at > VALID:
        out.append(f"The prescription of {day} is more than six months old.")
    return out


def _decide(db: Session, req: RepeatRequest, doctor: StaffUser, status: str, note: str) -> None:
    """Only the first decision counts, also when two doctors press at once."""
    done = db.execute(
        update(RepeatRequest)
        .where(RepeatRequest.id == req.id, RepeatRequest.status == "requested")
        .values(
            status=status,
            decided_by=doctor.id,
            decided_at=datetime.now(timezone.utc),
            decision_note=note,
        )
        .execution_options(synchronize_session=False)
    )
    if done.rowcount != 1:
        raise HTTPException(409, "This request has already been answered.")
    db.refresh(req)
    words = {"approved": "Approved", "declined": "Declined", "visit": "Asked the patient to come in"}
    close_tasks(db, req.practice_id, f"repeat:{req.id}", outcome=words[status], actor=doctor.id)
    _record(db, req, doctor.id, status)
    # Neither the medicine nor the answer: the phone shows this when it is locked.
    ready = status == "approved"
    notify_patient(
        db,
        db.get(Patient, req.patient_id),
        "Your repeat prescription is ready" if ready else "The doctor answered your request",
        f"{doctor.full_name} has {'approved a repeat prescription' if ready else 'answered your request'}. "
        "Open Repeat prescriptions in the practice app or website to see it"
        + (", or ask for it at reception." if ready else "."),
        {"type": "repeat", "request_id": req.id},
    )


def approve(db: Session, req: RepeatRequest, doctor: StaffUser, confirm: bool) -> RepeatRequest:
    """The caller commits."""
    db.flush()
    reserve_patient(db, req.patient_id)
    db.refresh(req)
    warned = warnings(db, req)
    if req.status == "requested" and warned and not confirm:
        raise HTTPException(409, f"{warned[0]} Confirm that you want to prescribe it again.")
    _decide(db, req, doctor, "approved", "")
    now = datetime.now(timezone.utc)
    rx = {**req.prescription, "repeats": 0}
    c = Consultation(
        practice_id=req.practice_id,
        patient_id=req.patient_id,
        practitioner_id=doctor.id,
        status=ConsultationStatus.signed,
        prescriptions=[rx],
        patient_summary=f"Repeat prescription: {rx_line(rx)}.",
        notes="Repeat prescription, approved without a visit.",
        bill_to="no_charge",
        signed_at=now,
        signed_by=doctor.id,
        created_at=now,
    )
    db.add(c)
    db.flush()
    db.add(
        ConsultationVersion(
            consultation_id=c.id,
            version=1,
            snapshot={"prescriptions": [rx], "repeat_of": req.consultation_id},
            edited_by=doctor.id,
        )
    )
    req.new_consultation_id = c.id
    audit.record(
        db,
        practice_id=c.practice_id,
        actor=doctor.id,
        action="sign",
        entity="consultation",
        entity_id=c.id,
        detail={"repeat_request": req.id},
    )
    db.flush()
    practice_id, new_id = c.practice_id, c.id
    after_commit(db, lambda: hub.notify(practice_id, {"type": "visit.signed", "id": new_id}))
    return req


def decline(db: Session, req: RepeatRequest, doctor: StaffUser, message: str) -> RepeatRequest:
    """The patient reads the message. The caller commits."""
    _decide(db, req, doctor, "declined", message.strip())
    return req


def ask_visit(db: Session, req: RepeatRequest, doctor: StaffUser, message: str) -> RepeatRequest:
    _decide(db, req, doctor, "visit", message.strip() or SEE_YOU_FIRST)
    return req

