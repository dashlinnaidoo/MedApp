"""The work queue for staff. Each person sees their own role's tasks and their own."""

from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Appointment, Patient, StaffUser, Task, TaskEvent
from ..schemas import (
    TaskAssignIn,
    TaskDetailOut,
    TaskEventOut,
    TaskIn,
    TaskNoteIn,
    TaskOut,
    TaskOutcomeIn,
    TaskPersonOut,
    TaskSummaryOut,
)
from ..security import current_user
from ..tasks import (
    CLINICAL_ROLES,
    KINDS,
    NEEDS_OUTCOME,
    OPEN,
    PRESSING_FIRST,
    change,
    on_plate_of,
    open_task,
    visible_to,
)

router = APIRouter(prefix="/tasks", tags=["tasks"])
DB = Annotated[Session, Depends(get_db)]
User = Annotated[StaffUser, Depends(current_user)]
FINISHED = "This task is already finished. Refresh to see how it ended."


def task_outs(db: Session, practice_id: str, tasks: list[Task]) -> list[TaskOut]:
    """Tasks with the names and labels a screen needs."""
    people = {u.id: u for u in db.scalars(select(StaffUser).where(StaffUser.practice_id == practice_id))}
    ids = {t.patient_id for t in tasks if t.patient_id}
    patients = (
        {
            p.id: f"{p.first_name} {p.last_name}"
            for p in db.scalars(select(Patient).where(Patient.id.in_(ids)))
        }
        if ids
        else {}
    )
    now = datetime.now(timezone.utc)
    out = []
    for t in tasks:
        o = TaskOut.model_validate(t)
        info = KINDS.get(t.kind)
        o.kind_label = info.label if info else t.kind
        o.clinical = bool(info and info.clinical)
        o.patient_name = patients.get(t.patient_id, "")
        person = people.get(t.assigned_to_id)
        if person is not None and person.is_active:
            o.assigned_to_name = person.full_name
        else:
            o.assigned_to_id = None
        o.overdue = t.status in OPEN and t.due_at is not None and t.due_at < now
        o.needs_outcome = t.priority in NEEDS_OUTCOME
        out.append(o)
    return out


def _one(db: Session, user: StaffUser, task: Task) -> TaskOut:
    return task_outs(db, user.practice_id, [task])[0]


def _get(db: Session, user: StaffUser, task_id: str) -> Task:
    t = db.scalar(
        select(Task).where(Task.id == task_id, Task.practice_id == user.practice_id, visible_to(user))
    )
    if t is None:
        raise HTTPException(404, "Task not found")
    return t


def _changed(db: Session, user: StaffUser, task: Task, action: str, note: str = "", **values) -> TaskOut:
    if not change(db, task, action, user.id, note, **values):
        db.rollback()
        raise HTTPException(409, FINISHED)
    db.commit()
    return _one(db, user, task)


@router.get("", response_model=list[TaskOut])
def list_tasks(
    user: User,
    db: DB,
    mine: bool = False,
    status: Literal["open", "in_progress", "done", "cancelled", "finished", "all"] = "open",
    kind: str | None = None,
    patient_id: str | None = None,
    appointment_id: str | None = None,
):
    """``status=open`` includes tasks somebody has started. Most pressing first;
    finished tasks newest first."""
    stmt = select(Task).where(Task.practice_id == user.practice_id, visible_to(user))
    if mine:
        stmt = stmt.where(on_plate_of(user))
    groups = {"open": OPEN, "finished": ("done", "cancelled")}
    if status != "all":
        stmt = stmt.where(Task.status.in_(groups.get(status, (status,))))
    for column, value in (
        (Task.kind, kind),
        (Task.patient_id, patient_id),
        (Task.appointment_id, appointment_id),
    ):
        if value:
            stmt = stmt.where(column == value)
    finished = status in ("done", "cancelled", "finished")
    order = (Task.completed_at.desc(), Task.id) if finished else PRESSING_FIRST
    limit = 200 if finished else 1000
    return task_outs(db, user.practice_id, list(db.scalars(stmt.order_by(*order).limit(limit))))


@router.get("/summary", response_model=TaskSummaryOut)
def summary(user: User, db: DB):
    """Open tasks this person can see, counted per kind, and how many are theirs to do."""
    here = (Task.practice_id == user.practice_id, visible_to(user), Task.status.in_(OPEN))
    kinds = db.execute(select(Task.kind, func.count()).where(*here).group_by(Task.kind)).all()

    def count(*more) -> int:
        return db.scalar(select(func.count()).select_from(Task).where(*here, *more))

    return TaskSummaryOut(
        total=sum(n for _, n in kinds),
        mine=count(on_plate_of(user)),
        urgent=count(Task.priority == "urgent"),
        overdue=count(Task.due_at < datetime.now(timezone.utc)),
        kinds=[
            {"kind": k, "label": KINDS[k].label if k in KINDS else k, "count": n} for k, n in sorted(kinds)
        ],
    )


@router.post("", response_model=TaskOut, status_code=201)
def add_task(body: TaskIn, user: User, db: DB):
    """A task somebody adds by hand."""
    clinical = KINDS[body.kind].clinical
    if clinical and user.role.value not in CLINICAL_ROLES:
        raise HTTPException(403, "Only doctors and nurses can add a clinical follow-up")
    role = body.assigned_role.value if body.assigned_role else KINDS[body.kind].role
    if clinical and role not in CLINICAL_ROLES:
        raise HTTPException(422, "A clinical follow-up can only go to a doctor or a nurse")
    if body.assigned_to_id:
        person = _assignee(db, user, body.assigned_to_id, clinical)
        role = body.assigned_role.value if body.assigned_role else person.role.value
    patient_id = body.patient_id
    if patient_id:
        p = db.get(Patient, patient_id)
        if p is None or p.practice_id != user.practice_id:
            raise HTTPException(404, "Patient not found")
    if body.appointment_id:
        a = db.get(Appointment, body.appointment_id)
        if a is None or a.practice_id != user.practice_id or (patient_id and a.patient_id != patient_id):
            raise HTTPException(404, "Appointment not found")
        patient_id = a.patient_id
    t = open_task(
        db,
        user.practice_id,
        body.kind,
        body.title.strip(),
        role=role,
        dedupe_key=f"manual:{user.id}:{body.request_id}" if body.request_id else None,
        assigned_to_id=body.assigned_to_id,
        priority=body.priority,
        due_at=body.due_at,
        detail=body.detail.strip(),
        patient_id=patient_id,
        appointment_id=body.appointment_id,
        created_by=user.id,
    )
    db.commit()
    return _one(db, user, t)


@router.get("/people", response_model=list[TaskPersonOut])
def people(user: User, db: DB):
    """Everyone a task can be given to."""
    return db.scalars(
        select(StaffUser)
        .where(StaffUser.practice_id == user.practice_id, StaffUser.is_active.is_(True))
        .order_by(StaffUser.full_name)
    ).all()


@router.get("/{task_id}", response_model=TaskDetailOut)
def get_task(task_id: str, user: User, db: DB):
    t = _get(db, user, task_id)
    events = db.scalars(select(TaskEvent).where(TaskEvent.task_id == t.id).order_by(TaskEvent.id))
    return TaskDetailOut(
        **_one(db, user, t).model_dump(), events=[TaskEventOut.model_validate(e) for e in events]
    )


def _assignee(db: Session, user: StaffUser, staff_id: str, clinical: bool) -> StaffUser:
    person = db.get(StaffUser, staff_id)
    if person is None or person.practice_id != user.practice_id:
        raise HTTPException(404, "Staff member not found")
    if not person.is_active:
        raise HTTPException(422, f"{person.full_name} no longer works here. Please choose someone else.")
    if clinical and person.role.value not in CLINICAL_ROLES:
        raise HTTPException(422, "This task has clinical details, so it can only go to a doctor or a nurse")
    return person


@router.post("/{task_id}/assign", response_model=TaskOut)
def assign(task_id: str, body: TaskAssignIn, user: User, db: DB):
    """Give the task to a person, or (with no one) back to everyone in the role."""
    t = _get(db, user, task_id)
    note = "Anyone in the role can take it."
    if body.assigned_to_id:
        person = _assignee(db, user, body.assigned_to_id, KINDS[t.kind].clinical)
        note = f"Given to {person.full_name}."
    # The new person hasn't started it yet.
    return _changed(db, user, t, "assigned", note, assigned_to_id=body.assigned_to_id, status="open")


@router.post("/{task_id}/start", response_model=TaskOut)
def start(task_id: str, user: User, db: DB):
    """Tell colleagues you're busy with it."""
    t = _get(db, user, task_id)
    if t.status == "in_progress" and t.assigned_to_id == user.id:
        return _one(db, user, t)
    return _changed(db, user, t, "started", status="in_progress", assigned_to_id=user.id)


def _finish(db: Session, user: StaffUser, t: Task, status: str, outcome: str) -> TaskOut:
    return _changed(
        db,
        user,
        t,
        status,
        outcome,
        status=status,
        outcome=outcome or None,
        completed_at=datetime.now(timezone.utc),
        completed_by=user.id,
    )


@router.post("/{task_id}/done", response_model=TaskOut)
def done(task_id: str, body: TaskOutcomeIn, user: User, db: DB):
    t = _get(db, user, task_id)
    outcome = body.outcome.strip()
    if t.status in OPEN and t.priority in NEEDS_OUTCOME and not outcome:
        raise HTTPException(422, "Write a short note on what was done: this task is urgent or high priority.")
    return _finish(db, user, t, "done", outcome)


@router.post("/{task_id}/cancel", response_model=TaskOut)
def cancel(task_id: str, body: TaskOutcomeIn, user: User, db: DB):
    t = _get(db, user, task_id)
    outcome = body.outcome.strip()
    if t.status in OPEN and not outcome:
        raise HTTPException(422, "Say why this task isn't needed.")
    return _finish(db, user, t, "cancelled", outcome)


@router.post("/{task_id}/note", response_model=TaskOut)
def note(task_id: str, body: TaskNoteIn, user: User, db: DB):
    t = _get(db, user, task_id)
    return _changed(db, user, t, "note", body.note.strip(), kind=t.kind)
