"""The practice's work queue: who needs to do what, by when.

Other modules open a task when something needs a person, and close it when the
thing itself is done (the result is reviewed, the booking is moved):

    open_task(db, practice_id, "move_booking", "Move Joseph's booking", role="receptionist",
              dedupe_key=f"move_booking:{appt.id}", appointment_id=appt.id)
    close_tasks(db, practice_id, f"move_booking:{appt.id}", outcome="Moved", actor=user.id)

The dedupe key makes this safe to repeat: there is only ever one open task per
key. Neither function commits; the caller does, with the change that caused it.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, or_, select, true, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from . import audit
from .after_commit import after_commit
from .models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    Patient,
    Practice,
    Role,
    StaffUser,
    Task,
    TaskEvent,
)
from .notifications import notify_staff
from .realtime import hub
from .scheduling import UPCOMING, bookings_to_move
from .services import WAITING, day_bounds, local_when

OPEN = ("open", "in_progress")
PRIORITIES = ("urgent", "high", "normal", "low")
NEEDS_OUTCOME = ("urgent", "high")
CLINICAL_ROLES = ("doctor", "nurse")


@dataclass(frozen=True)
class KindInfo:
    label: str
    role: str
    completion: str = ""
    # Clinical work is only ever shown to doctors and nurses.
    clinical: bool = False


# Every kind of task. A section that needs a new kind adds it here, so that
# whether it is clinical is always a decision somebody made.
KINDS: dict[str, KindInfo] = {
    "general": KindInfo("Other tasks", "receptionist"),
    "clinical": KindInfo("Clinical follow-up", "doctor", clinical=True),
    "result_review": KindInfo(
        "Results to review", "doctor", "A doctor has reviewed the result.", clinical=True
    ),
    "expected_result": KindInfo(
        "Results that haven't arrived",
        "nurse",
        "The result is captured, or is no longer needed.",
        clinical=True,
    ),
    "repeat_request": KindInfo(
        "Repeat prescription requests", "doctor", "The request is approved or declined.", clinical=True
    ),
    "referral_follow_up": KindInfo(
        "Referrals to follow up",
        "doctor",
        "The patient has been seen, or the referral is closed.",
        clinical=True,
    ),
    # Reception phones the patient, so this one says nothing about who or why.
    "referral_check": KindInfo(
        "Referrals to ask about", "receptionist", "The patient has been, or no longer needs to go."
    ),
    "move_booking": KindInfo("Bookings to move", "receptionist", "The booking is moved or cancelled."),
    "verify_aid": KindInfo(
        "Medical aid to verify", "receptionist", "The medical aid details are checked against the card."
    ),
    "prepare_visit": KindInfo("Visits to prepare", "receptionist", "Everything the visit needs is in place."),
    "missed_visit": KindInfo(
        "Missed visits", "receptionist", "The patient is booked again, or doesn't want to be."
    ),
    "book_follow_up": KindInfo("Follow-ups to book", "receptionist", "The follow-up visit is booked."),
    "patient_message": KindInfo("Messages to answer", "receptionist", "The patient has an answer."),
    "medical_message": KindInfo(
        "Medical messages to answer", "nurse", "The patient has an answer.", clinical=True
    ),
    "emergency_message": KindInfo(
        "Possible emergencies", "receptionist", "Someone has spoken to the patient."
    ),
    "send_claim": KindInfo(
        "Claims to send", "billing_admin", "The claim is sent and the reference is captured."
    ),
    "correct_claim": KindInfo("Claims to correct", "billing_admin", "The claim is corrected and sent again."),
    "follow_up_claim": KindInfo("Claims to follow up", "billing_admin", "The scheme's answer is captured."),
    "short_payment": KindInfo(
        "Short payments from schemes",
        "billing_admin",
        "The scheme is asked again, the patient is billed or the rest is written off.",
    ),
    "collect_payment": KindInfo("Accounts to collect", "billing_admin", "The account is paid or arranged."),
}
CLINICAL_KINDS = tuple(k for k, v in KINDS.items() if v.clinical)


def actor_name(db: Session, actor: str) -> str:
    if actor.startswith("patient:"):
        return "Patient"
    who = db.get(StaffUser, actor)
    return who.full_name if who else "MediFlow"


def _happened(db: Session, task: Task, action: str, actor: str, note: str = "") -> None:
    """The task's history, the audit log and a nudge to every open screen."""
    db.add(
        TaskEvent(
            practice_id=task.practice_id,
            task_id=task.id,
            action=action,
            actor=actor,
            actor_name=actor_name(db, actor),
            note=note,
        )
    )
    audit.record(
        db,
        practice_id=task.practice_id,
        actor=actor,
        action=f"task_{action}",
        entity="task",
        entity_id=task.id,
        detail={"kind": task.kind},
    )
    practice_id = task.practice_id
    after_commit(db, lambda: hub.notify(practice_id, {"type": "tasks.changed"}), once=f"tasks:{practice_id}")


def change(db: Session, task: Task, action: str, actor: str, note: str = "", **values) -> bool:
    """Change a task only while it is still open, so of two people pressing Done
    at once, one gets through. False means it was already finished."""
    done = db.execute(
        update(Task)
        .where(Task.id == task.id, Task.status.in_(OPEN))
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if done.rowcount != 1:
        return False
    db.refresh(task)
    _happened(db, task, action, actor, note)
    return True


def _open_with_key(db: Session, practice_id: str, dedupe_key: str) -> Task | None:
    return db.scalar(
        select(Task).where(
            Task.practice_id == practice_id, Task.dedupe_key == dedupe_key, Task.status.in_(OPEN)
        )
    )


def _insert_new(db: Session, values: dict) -> bool:
    """Add the row unless another request just opened the same work."""
    index = next(i for i in Task.__table__.indexes if i.name == "uq_tasks_open_dedupe_key")
    dialect = {"sqlite": sqlite, "postgresql": postgresql}[db.get_bind().dialect.name]
    stmt = (
        dialect.insert(Task)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[Task.practice_id, Task.dedupe_key],
            index_where=index.dialect_options["sqlite"]["where"],
        )
        .returning(Task.id)
    )
    # The row count of an insert isn't reliable on PostgreSQL; the returned id is.
    return db.scalar(stmt) is not None


def open_task(
    db: Session,
    practice_id: str,
    kind: str,
    title: str,
    *,
    role: str,
    dedupe_key: str | None = None,
    assigned_to_id: str | None = None,
    priority: str = "normal",
    due_at: datetime | None = None,
    detail: str = "",
    patient_id: str | None = None,
    appointment_id: str | None = None,
    invoice_id: str | None = None,
    related: tuple[str, str] | None = None,
    link: str | None = None,
    completion: str = "",
    created_by: str = "system",
) -> Task:
    """Open a task, or bring the open one with the same key up to date.

    ``related`` is (type, id), e.g. ("result", result.id). ``link`` is the staff
    website page where the work is done. Updating never takes a task away from
    whoever has it, and never undoes an escalation.
    """
    if kind not in KINDS:
        raise ValueError(f"Add the task kind {kind!r} to tasks.KINDS first")
    if priority not in PRIORITIES:
        raise ValueError(f"Unknown priority {priority!r}")
    info = KINDS[kind]
    role = Role(role).value
    if assigned_to_id:
        person = db.get(StaffUser, assigned_to_id)
        if person is None or not person.is_active or person.practice_id != practice_id:
            assigned_to_id = None
    fresh = {
        "title": title[:200],
        "detail": detail,
        "due_at": due_at,
        "link": link,
        "patient_id": patient_id,
        "appointment_id": appointment_id,
        "invoice_id": invoice_id,
        "related_type": related[0] if related else None,
        "related_id": related[1] if related else None,
        "completion_criteria": completion or info.completion,
    }
    db.flush()  # the session doesn't flush by itself, and the lookup must see everything so far
    for _ in range(5):  # the other request's task may be closed before we can read it
        task = _open_with_key(db, practice_id, dedupe_key) if dedupe_key else None
        if task is not None:
            return _bring_up_to_date(db, task, fresh, assigned_to_id, priority, created_by)
        new_id = str(uuid.uuid4())
        if _insert_new(
            db,
            {
                "id": new_id,
                "practice_id": practice_id,
                "kind": kind,
                "dedupe_key": dedupe_key,
                "priority": priority,
                "assigned_role": role,
                "assigned_to_id": assigned_to_id,
                # Overdue clinical work goes to all the doctors: a manager may not see it.
                "escalate_to_role": "doctor" if info.clinical else "practice_manager",
                "created_by": created_by,
                **fresh,
            },
        ):
            break
    else:
        raise RuntimeError(f"Could not open the task {dedupe_key!r}")
    task = db.get(Task, new_id)
    _happened(db, task, "opened", created_by)
    if priority == "urgent":
        _tell(db, [task], "Urgent task")
    return task


def _bring_up_to_date(
    db: Session, task: Task, fresh: dict, assigned_to_id: str | None, priority: str, actor: str
) -> Task:
    changes = {k: v for k, v in fresh.items() if v not in (None, "") and v != getattr(task, k)}
    if assigned_to_id and task.assigned_to_id is None:
        changes["assigned_to_id"] = assigned_to_id
    raised = PRIORITIES.index(priority) < PRIORITIES.index(task.priority)
    if priority != task.priority and (raised or task.escalated_at is None):
        changes["priority"] = priority
    if changes:
        for k, v in changes.items():
            setattr(task, k, v)
        db.flush()
        _happened(db, task, "updated", actor)
        if changes.get("priority") == "urgent":
            _tell(db, [task], "Urgent task")
    return task


def close_tasks(
    db: Session, practice_id: str, dedupe_key: str, *, outcome: str, actor: str = "system"
) -> int:
    """The work was done at its source. Returns how many tasks this closed (0 or 1)."""
    db.flush()
    task = _open_with_key(db, practice_id, dedupe_key)
    if task is None:
        return 0
    return int(
        change(
            db,
            task,
            "done",
            actor,
            outcome[:300],
            status="done",
            outcome=outcome[:300],
            completed_at=datetime.now(timezone.utc),
            completed_by=actor,
        )
    )


def open_tasks_for(
    db: Session, practice_id: str, *, appointment_id: str | None = None, patient_id: str | None = None
) -> list[Task]:
    """Open tasks about one visit or patient, most pressing first. This includes
    clinical ones: add ``visible_to(user)`` yourself before showing them to staff."""
    db.flush()
    stmt = select(Task).where(Task.practice_id == practice_id, Task.status.in_(OPEN))
    if appointment_id:
        stmt = stmt.where(Task.appointment_id == appointment_id)
    if patient_id:
        stmt = stmt.where(Task.patient_id == patient_id)
    return list(db.scalars(stmt.order_by(*PRESSING_FIRST)))


PRESSING_FIRST = (
    case({p: i for i, p in enumerate(PRIORITIES)}, value=Task.priority, else_=9),
    Task.due_at.is_(None),
    Task.due_at,
    Task.created_at,
    Task.id,
)


def visible_to(user: StaffUser):
    """Tasks for this person's role, given to them, or asked for by them. The
    practice manager sees everything except clinical work."""
    if user.role == Role.system_admin:
        return true()
    if user.role == Role.practice_manager:
        return Task.kind.not_in(CLINICAL_KINDS)
    # Work that was raised with the manager can still be done by the role that usually does it.
    usual = [k for k, v in KINDS.items() if v.role == user.role.value and k not in ("general", "clinical")]
    own = or_(
        Task.assigned_role == user.role.value,
        Task.assigned_to_id == user.id,
        Task.created_by == user.id,
        Task.escalated_at.is_not(None) & Task.kind.in_(usual),
    )
    return own if user.role.value in CLINICAL_ROLES else own & Task.kind.not_in(CLINICAL_KINDS)


def _nobody_has_it():
    """Unassigned, or with someone who no longer works here."""
    return or_(
        Task.assigned_to_id.is_(None),
        Task.assigned_to_id.in_(select(StaffUser.id).where(StaffUser.is_active.is_(False))),
    )


def on_plate_of(user: StaffUser):
    """What this person should do next: given to them, or waiting for anyone in their role."""
    return or_(Task.assigned_to_id == user.id, (Task.assigned_role == user.role.value) & _nobody_has_it())


def staff_in_role(db: Session, practice_id: str, role: str) -> list[str]:
    return list(
        db.scalars(
            select(StaffUser.id).where(
                StaffUser.practice_id == practice_id,
                StaffUser.role == Role(role),
                StaffUser.is_active.is_(True),
            )
        )
    )


def _tell(db: Session, tasks: list[Task], title: str) -> None:
    """A phone notification for whoever has these tasks (all in one practice and role).
    It names the kind of work only, never the patient."""
    first = tasks[0]
    people = (
        [first.assigned_to_id]
        if first.assigned_to_id
        else staff_in_role(db, first.practice_id, first.assigned_role)
    )
    what = KINDS[first.kind].label if len(tasks) == 1 else f"{len(tasks)} tasks"
    notify_staff(db, people, title, f"{what}. Open Tasks to see more.", {"type": "tasks"})


def escalate_overdue(db: Session, now: datetime | None = None) -> int:
    """Overdue tasks go up one priority and to the manager (clinical ones to all
    the doctors), once each. Commits practice by practice."""
    now = now or datetime.now(timezone.utc)
    total = 0
    for practice_id in db.scalars(select(Practice.id)).all():
        moved: dict[str, list[Task]] = {}
        for t in db.scalars(
            select(Task).where(
                Task.practice_id == practice_id,
                Task.status.in_(OPEN),
                Task.due_at < now,
                Task.escalated_at.is_(None),
            )
        ).all():
            up = PRIORITIES[max(PRIORITIES.index(t.priority) - 1, 0)]
            # A small practice may have no manager: then it stays where it is.
            there = staff_in_role(db, practice_id, t.escalate_to_role)
            handover = (
                {"assigned_role": t.escalate_to_role, "assigned_to_id": None, "status": "open"}
                if there
                else {}
            )
            claimed = db.execute(
                update(Task)
                .where(Task.id == t.id, Task.status.in_(OPEN), Task.escalated_at.is_(None))
                .values(escalated_at=now, priority=up, **handover)
                .execution_options(synchronize_session=False)
            )
            if claimed.rowcount != 1:
                continue
            db.refresh(t)
            _happened(db, t, "escalated", "system", "This task is overdue.")
            moved.setdefault(t.assigned_to_id or t.assigned_role, []).append(t)
        for tasks in moved.values():
            _tell(db, tasks, "Overdue")
            total += len(tasks)
        db.commit()
    return total


# --- tasks that open themselves ---------------------------------------------

SWEPT = ("move_booking", "verify_aid")
# This long before a visit, one "prepare_visit" task (see readiness.py) lists everything that
# is missing, including the medical aid. Until then an unchecked medical aid has its own task.
READY_WITHIN = timedelta(days=3)


def close_for_visit(db: Session, appt: Appointment, outcome: str, actor: str) -> None:
    """The booking was moved or cancelled, so nothing is left to do about it."""
    for kind in SWEPT:
        close_tasks(db, appt.practice_id, f"{kind}:{appt.id}", outcome=outcome, actor=actor)
    close_tasks(db, appt.practice_id, f"visit_ready:{appt.id}", outcome=outcome, actor=actor)


def close_verify_aid(db: Session, patient: Patient, actor: str) -> None:
    """The medical aid was checked, which covers every visit the patient has booked."""
    for t in open_tasks_for(db, patient.practice_id, patient_id=patient.id):
        if t.kind == "verify_aid" and t.dedupe_key:
            close_tasks(db, patient.practice_id, t.dedupe_key, outcome="Medical aid verified", actor=actor)


def _visits_to_verify(db: Session, practice_id: str, now: datetime) -> list[Appointment]:
    return list(
        db.scalars(
            select(Appointment)
            .join(Patient)
            .where(
                Appointment.practice_id == practice_id,
                or_(
                    Appointment.starts_at > now + READY_WITHIN,
                    and_(
                        Appointment.source == BookingSource.walk_in,
                        Appointment.starts_at >= now - timedelta(hours=12),
                    ),
                ),
                Appointment.starts_at <= now + timedelta(days=7),
                Appointment.status.in_((*UPCOMING, *WAITING, AppointmentStatus.with_doctor)),
                Patient.medical_aid_verified_at.is_(None),
                Patient.medical_aid_number.is_not(None),
                Patient.medical_aid_number != "",
            )
        )
    )


def _due_for_verifying(a: Appointment) -> datetime:
    """By the time the visit starts. A walk-in is already here, so by the end of the day."""
    return day_bounds(a.starts_at)[1] if a.source == BookingSource.walk_in else a.starts_at


def sweep_tasks(db: Session, now: datetime | None = None) -> int:
    """Open tasks for bookings to move and medical aids to verify, and close the
    ones that sorted themselves out (the doctor's day off was deleted, the visit
    has passed). A task somebody cancelled stays cancelled. Commits practice by
    practice, and returns how many tasks it opened or closed."""
    now = now or datetime.now(timezone.utc)
    total = 0
    for practice_id in db.scalars(select(Practice.id)).all():
        wanted: dict[str, dict] = {}
        for a in bookings_to_move(db, practice_id, now=now):
            wanted[f"move_booking:{a.id}"] = {
                "kind": "move_booking",
                "title": f"Move {a.patient_name}'s booking on {local_when(a.starts_at)}",
                "detail": f"{a.practitioner_name or 'The practice'} isn't available at that time any more.",
                "due_at": a.starts_at - timedelta(days=1),
                "priority": "high" if a.starts_at < now + timedelta(days=2) else "normal",
                "link": "/reception",
                "appt": a,
            }
        for a in _visits_to_verify(db, practice_id, now):
            wanted[f"verify_aid:{a.id}"] = {
                "kind": "verify_aid",
                "title": f"Check {a.patient_name}'s medical aid before {local_when(a.starts_at)}",
                "due_at": _due_for_verifying(a),
                "link": f"/patients/{a.patient_id}#medical-aid",
                "appt": a,
            }
        rows = db.execute(
            select(Task.dedupe_key, Task.status).where(
                Task.practice_id == practice_id, Task.kind.in_(SWEPT), Task.dedupe_key.is_not(None)
            )
        ).all()
        already = {key for key, status in rows if status in OPEN}
        dismissed = {key for key, status in rows if status == "cancelled"}
        for key, w in wanted.items():
            if key not in already and key not in dismissed:
                a = w.pop("appt")
                open_task(
                    db,
                    practice_id,
                    w.pop("kind"),
                    w.pop("title"),
                    role="receptionist",
                    dedupe_key=key,
                    patient_id=a.patient_id,
                    appointment_id=a.id,
                    **w,
                )
                total += 1
        for key in already - wanted.keys():
            total += close_tasks(db, practice_id, key, outcome="No longer needed")
        db.commit()
    return total
