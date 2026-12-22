# Section 2: Task centre and foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** One work queue for the practice, timed jobs that run by themselves, and push messages with an in-app copy.
**Architecture:** A `tasks` module other modules call to open and close work by a dedupe key. An in-process scheduler
claims each job through a `job_runs` row, so two servers don't both run it. All patient messages go through one function.
**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Next.js, Expo (existing).
**Spec:** docs/superpowers/specs/2026-12-22-first-release-design.md

## Global Constraints
The design file's list applies in full.

## Review Focus
- The same event twice (two results saved, job run twice): one open task, not two.
- A task is closed at the source (result reviewed): the task closes itself.
- The assigned person is deactivated: the task falls back to the role queue.
- Push fails or the patient has no phone: the message is still readable in the app or listed to print.
- A job raises: other jobs still run, and it is retried next time.

### Task 1: Faster, clock-proof tests
**Files:** `api/tests/conftest.py`, `api/tests/test_visit_workflow.py`
- [ ] In conftest patch `app.security.bcrypt.gensalt` to `rounds=4` (session-wide). Suite falls from ~195 s to well under 90 s.
- [ ] `test_calendar_link_and_week_and_day_reminders` fails after ~20:00 UTC because "+20 h" can be "today". Pin its clock by
  passing `now` to `send_reminders`. Check by running with the clock logic at 22:30 UTC. Commit.

### Task 2: Schema
**Files:** `api/app/models.py`, `api/migrations/versions/0009_first_release.py`, test `api/tests/test_migrations.py`
All ids are `String(36)` uuid unless noted; `practice_id` everywhere; statuses are `String(20)`, not DB enums.
- **tasks**: kind(40), title(200), detail Text, status open|in_progress|done|cancelled, priority urgent|high|normal|low,
  assigned_role(30), assigned_to_id→staff_users null, escalate_to_role(30) default practice_manager, due_at null,
  escalated_at null, patient_id null, appointment_id null, invoice_id null, related_type(40) null, related_id(36) null,
  dedupe_key(150) null indexed, completion_criteria(300), link(200) null (staff web path), created_by(100), created_at,
  completed_at null, completed_by null, outcome(300) null
- **task_events**: int id, task_id, action(30), actor(100), actor_name(200), note Text, at
- **staff_devices**: as patient_devices, with staff_id
- **job_runs**: name(50) pk, last_started_at null, last_finished_at null, last_error Text null (no practice_id)
- **conversations**: patient_id, topic(40), subject(200), status open|closed, needs_staff bool, assigned_to_id null,
  last_message_at, staff_read_at null, patient_read_at null, created_at
- **conversation_messages**: conversation_id, sender patient|staff|assistant|practice, sender_name(200), body Text,
  action(40) null (portal view to open), created_at
- **claims**: invoice_id unique, patient_id, scheme(100), member_number(50), status
  ready|needs_correction|submitted|pending|accepted|rejected|part_paid|paid|closed, submitted_at null, submitted_via(40)
  null, scheme_reference(100) null, responded_at null, claimed_cents int, approved_cents int null, rejection_category(40)
  null, rejection_reason(300) null, follow_up_on Date null, owner_id null, attempt int default 0, created_at, updated_at
- **claim_events**: int id, claim_id, event(40), status(20), reference(100) null, amount_cents null, note Text,
  actor(100), actor_name(200), at
- **benefit_checks**: patient_id, appointment_id null, membership_status active|suspended|ended|unknown, valid_until Date
  null, benefits Text, covers_cents int null, copay_cents int null, authorisation_required bool, authorisation_number(60)
  null, checked_via(40), reference(100) null, checked_by_name(200), checked_at
- **scheme_rules**: scheme(100) unique with practice, required_documents JSON list, how_to_claim Text,
  authorisation_note Text
- **visit_preps**: appointment_id unique, token_hash(100) null indexed, link_sent_at, details_confirmed_at,
  forms_completed_at, consent_at, cost_shown JSON null, cost_accepted_at (all null)
- **practice_forms**: title(200), intro Text, questions JSON, applies_to new|all, active bool, version int
- **form_responses**: form_id, form_version, patient_id, appointment_id null, answers JSON, signed_name(200), submitted_at
- **waitlist_entries**: patient_id, practitioner_id null, from_day Date, to_day Date, part_of_day any|morning|afternoon,
  visit_type(100), status waiting|offered|booked|cancelled|expired, created_at
- **waitlist_offers**: entry_id, practitioner_id, starts_at, duration_minutes, status open|accepted|declined|expired,
  expires_at, created_at
- **visit_types**: name(100), minutes int, online bool, active bool, tariff_code(20) null, order int; unique (practice, name)
- **urgent_slots**: practitioner_id, weekday int, start_time Time, minutes int
- **referrals**: patient_id, consultation_id null, practitioner_id, to_name(200), to_speciality(100), reason Text,
  letter Text, status draft|issued|seen|closed, issued_at null, follow_up_on Date null, created_at
- **repeat_requests**: patient_id, requested_by_id, consultation_id, prescription JSON, note Text, status
  requested|approved|declined, decided_by null, decided_at null, decision_note Text, created_at
- **expected_results**: patient_id, consultation_id null, kind lab|radiology, description(200), due_on Date, status
  waiting|received|cancelled, result_id null, created_by, created_at
- New columns, all nullable or defaulted. practices: opening_hours Text, directions Text, emergency_note Text.
  patients: medical_aid_valid_until Date. appointments: confirmed_at, with_nurse_at, ready_at, with_doctor_at,
  completed_at, delay_notified_at, missed_message_sent_at (UTC), rescheduled_from_id(36), nurse_prep(200).
  consultations: follow_up_due Date, follow_up_invited_at. invoices: last_reminder_at. tariffs: show_to_patients bool.
- [ ] Test `test_migrations_match_models`: upgrade an empty SQLite file to head, then
  `alembic.autogenerate.compare_metadata` returns no added/removed table or column. Then downgrade to base succeeds.
- [ ] Implement, run, commit.

### Task 3: Task engine
**Files:** create `api/app/tasks.py`, `api/app/routers/tasks.py`; modify `main.py`; test `api/tests/test_tasks.py`
**Produces:**
```python
def open_task(db, practice_id, kind, title, *, role, dedupe_key=None, assigned_to_id=None, priority="normal", due_at=None,
              detail="", patient_id=None, appointment_id=None, invoice_id=None, related=None, link=None,
              completion="", created_by="system") -> Task      # existing open task with that key is updated, not duplicated
def close_tasks(db, practice_id, dedupe_key, *, outcome, actor="system") -> int
def open_tasks_for(db, practice_id, *, appointment_id=None, patient_id=None) -> list[Task]
def escalate_overdue(db, now=None) -> int   # overdue + not escalated: priority up one, assigned to escalate_to_role, event, notify
```
Callers commit. `KINDS: dict[str, KindInfo]` holds label, default role, default completion criteria.
**API:** `GET /tasks?mine&status&kind&patient_id&appointment_id` (visible: own role's or own; practice_manager sees all; sorted
priority then due), `GET /tasks/summary` counts per kind, `POST /tasks` (manual), `POST /tasks/{id}/assign|start|done|cancel|note`,
`GET /tasks/{id}` with events. Done needs an outcome note when priority is urgent or high. A clinical task (results,
repeats, referrals) is visible to doctors/nurses only.
- [ ] Tests: dedupe; reopen after done creates a new one; role visibility; other practice 404; double "done" gives 409 and
  one event; escalation raises priority once; deactivated assignee falls back to role.
- [ ] Implement, commit.

### Task 4: Messages and push
**Files:** `notifications.py`, `config.py`, `routers/portal.py`, `routers/staff.py`, test `test_messages.py`
- `push_provider: "expo" | "console"`, default expo; conftest forces console. Separate from `sms_provider`.
- `notify_patient(db, patient, title, body, data)` is the one way in; `send_to_patient(db, patient, body)` calls it with
  title "MediFlow". Proxy and in-person patients keep today's behaviour. Every message is an `OutboundMessage` with a title.
- `notify_staff(db, staff_ids, title, body, data)`; `POST /staff-devices`, `/staff-devices/remove`.
- `GET /portal/notifications` lists the family's last 50 messages (never sign-in codes).
- Push goes out **after** commit (SQLAlchemy `after_commit` hook on the session), so a rolled-back change sends nothing and a
  slow push server doesn't hold a lock. Remove devices Expo reports as `DeviceNotRegistered`.
- [ ] Tests for each bullet. Implement, commit.

### Task 5: Jobs run by themselves
**Files:** `jobs.py`, `main.py`, `config.py`, `test_jobs.py`
- `JOBS: dict[str, Job(fn(db, now) -> int, every: timedelta)]`; `run_due(now=None)`; claims by conditional UPDATE on
  `job_runs`; error stored, others continue. A background thread in lifespan runs it each minute when `run_jobs=True`
  (default True; False in tests). `python -m app.jobs reminders|all` still works.
- Jobs: reminders (15 min), escalate_overdue (15 min), sweep_tasks (15 min).
- [ ] Tests: two runners at once run a job once; a raising job doesn't stop others; not due is skipped. Commit.

### Task 6: Tasks that open themselves
- Result captured unreviewed → `result_review:{id}`, doctor, urgent if finding urgent; review closes it.
- Booking to move → `move_booking:{appt}`, receptionist; moved/cancelled closes it. Medical aid not verified and visit
  within 7 days → `verify_aid:{appt}`; verify closes it. These two come from `sweep_tasks`, which also closes stale ones.
- [ ] Tests per bullet. Commit.

### Task 7: Screens
- Web `/tasks` ("Tasks" in StaffNav with an open count, all staff roles): groups by kind like the spec's action centre,
  filters mine/all/overdue, open → detail with history, assign, start, done, note. Live through `/ws/queue`.
- Web visit panel component `web/app/VisitTasks.tsx` `<VisitTasks appointmentId/>`: outstanding tasks, who has them, and
  activity history from the audit log (`GET /appointments/{id}/activity`, plain wording, no clinical text). Mount as an
  expandable row on the day sheet.
- Mobile: Tasks list for doctors/nurses with done; staff push registration at sign-in; patient "Messages" list.
- Portal: the same messages list.
- [ ] `npm run build`, `npm run typecheck`. Screenshot each screen against the seeded API and look at it. Commit.
- [ ] Seed: a few tasks of several kinds. README and docs updated (no more scheduler step). Commit.
