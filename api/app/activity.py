"""The story of one visit in plain words, from the audit log.

It only says what happened, when and who did it. Nothing clinical is included,
because reception reads it too.
"""

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .models import Appointment, AuditLog, Claim, Consultation, Invoice, StaffUser, Task
from .schemas import ActivityOut
from .tasks import visible_to

STATUS_WORDS = {
    "booked": "Set back to booked",
    "confirmed": "Confirmed",
    "checked_in": "Checked in",
    "with_nurse": "Went in to the nurse",
    "ready_for_doctor": "Ready for the doctor",
    "with_doctor": "Went in to the doctor",
    "completed": "Visit finished",
    "cancelled": "Cancelled",
    "no_show": "Marked as didn't arrive",
}
# (entity, action) -> words. Anything not listed isn't shown.
WORDS = {
    ("appointment", "create"): "Booked",
    ("appointment", "cancel"): "Cancelled",
    ("appointment", "confirm"): "Confirmed",
    ("appointment", "move"): "Moved to another time",
    ("appointment", "check_in"): "Checked in",
    ("appointment", "prep_link"): "Link to get ready sent",
    ("appointment", "prep_details"): "Details confirmed",
    ("appointment", "prep_form"): "Form filled in",
    ("appointment", "prep_consent"): "Agreed to the privacy notice",
    ("appointment", "prep_cost"): "Agreed to the cost",
    ("appointment", "nurse_prep"): "Note for the nurse changed",
    ("appointment", "vitals_done"): "Finished with the nurse, waiting for the doctor",
    ("consultation", "create"): "Visit notes opened",
    ("consultation", "sign"): "Visit signed and finished",
    ("consultation", "amend"): "Signed visit notes changed",
    ("claim", "sent"): "Claim marked as sent to the medical aid",
    ("claim", "accepted"): "Medical aid accepted the claim",
    ("claim", "rejected"): "Medical aid rejected the claim",
    ("claim", "part_paid"): "Medical aid paid part of the claim",
    ("claim", "paid"): "Medical aid paid the claim",
    ("claim", "closed"): "Claim closed",
}
TASK_WORDS = {
    "task_opened": "Task added",
    "task_started": "Task started",
    "task_assigned": "Task given to someone",
    "task_escalated": "Task overdue",
    "task_done": "Task done",
    "task_cancelled": "Task not needed",
}


def _words(row: AuditLog, titles: dict[str, str]) -> str | None:
    detail = row.detail or {}
    if row.entity == "task":
        words = TASK_WORDS.get(row.action)
        return f"{words}: {titles[row.entity_id]}" if words else None
    if row.entity == "appointment" and row.action == "status":
        return "Moved to another time" if detail.get("moved_to") else STATUS_WORDS.get(detail.get("to"))
    if row.entity == "appointment" and row.action == "call":
        return f"Called in to {detail.get('room') or detail.get('to')}"
    return WORDS.get((row.entity, row.action))


def _who(actor: str, staff: dict[str, str]) -> str:
    if actor.startswith("patient:"):
        return "Patient"
    return staff.get(actor) or ("Check-in kiosk" if actor == "kiosk" else "MediFlow")


def visit_activity(db: Session, appt: Appointment, user: StaffUser) -> list[ActivityOut]:
    """Oldest first. Tasks this person may not see are left out."""
    titles = {t.id: t.title for t in db.scalars(select(Task).where(
        Task.practice_id == appt.practice_id, Task.appointment_id == appt.id, visible_to(user)))}
    consultations = select(Consultation.id).where(
        Consultation.practice_id == appt.practice_id, Consultation.appointment_id == appt.id)
    claims = select(Claim.id).join(Invoice, Invoice.id == Claim.invoice_id).where(
        Claim.practice_id == appt.practice_id, Invoice.consultation_id.in_(consultations))
    rows = db.scalars(select(AuditLog).where(
        AuditLog.practice_id == appt.practice_id,
        or_(and_(AuditLog.entity == "appointment", AuditLog.entity_id == appt.id),
            and_(AuditLog.entity == "consultation", AuditLog.entity_id.in_(consultations)),
            and_(AuditLog.entity == "claim", AuditLog.entity_id.in_(claims)),
            and_(AuditLog.entity == "task", AuditLog.entity_id.in_(titles))),
    ).order_by(AuditLog.id))
    staff = {u.id: u.full_name for u in db.scalars(select(StaffUser).where(
        StaffUser.practice_id == appt.practice_id))}
    return [ActivityOut(at=r.at, what=what, who=_who(r.actor, staff))
            for r in rows if (what := _words(r, titles))]
