# Section 4: Before the visit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Patients arrive with details, forms, consent and costs done; reception only deals with exceptions.
**Architecture:** `readiness.py` computes a checklist from live data (nothing cached). `waitlist.py` and `booking.py` hold offer and move rules.
**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Next.js, Expo (existing)
**Spec:** docs/superpowers/specs/2026-12-22-first-release-design.md (its global constraints apply in full)
**Migration revision reserved:** 0011 (only if a column is missing)

## Review Focus
- Two waiting patients accept the same slot; or reception books it while an offer is open: one wins, the other is told plainly.
- A registration link is old, used after the visit, or guessed.
- A patient moves a booking to a time that has just gone: the old booking stays.
- A parent completes forms for a child; a dependant without a phone.
- A form is edited after some patients have answered it: old answers keep their questions.

Every task: write the failing tests named below first, watch them fail, implement, run them, commit.

### Task 1: Visit types and urgent slots (4.9)
CRUD `/visit-types` (manager) and `/staff/{id}/urgent-slots` (that doctor, reception or manager). `open_slots(db, practice_id, practitioner_id, day, minutes=None, include_urgent=False)`:
starts stay on the schedule grid and the whole length must fit. Patients never see urgent slots; staff see them marked "Urgent". Booking uses the type's
length; unknown type text keeps today's behaviour. Portal and app list the online types from `GET /portal/visit-types`.
- [ ] Tests: 30-minute visit needs two free 15s; doesn't run past closing; urgent hidden from the portal and refused if posted; old bookings unaffected.

### Task 2: Confirm and move (4.6, 4.8)
**Produces** `booking.move(db, appt, starts_at, practitioner_id, actor) -> Appointment`: same row keeps its reference; resets reminders and confirmation; records from/to in audit.
`POST /portal/appointments/{id}/confirm`, `/move`. The day-before reminder asks the patient to confirm in the app. Moving allowed until the start time.
Patient book, cancel, confirm and move all `hub.notify`. Buttons in portal and app; "Confirmed" pill for staff.
- [ ] Tests: confirm twice; move to a taken slot leaves the original; dependants; move frees the old slot; notify called.

### Task 3: Waiting list (4.7)
`waitlist.offer_slot(db, practitioner_id, starts_at, minutes) -> WaitlistOffer | None`: first waiting entry that fits doctor, dates, part of day and length, and isn't
already booked then; one open offer per slot; expires after 30 min or at the start time, not sent within 60 min of the start. Called after a cancel or
move. Job `waitlist` (every minute) expires offers and offers to the next. `accept` locks the calendar and re-checks. Patient joins from the
booking page when no time suits; reception sees and edits the list on `/book`.
- [ ] Tests: order, filters, expiry to next, accept race, reception books first, decline, cancelled entry.

### Task 4: Forms, link and consent (4.1)
Manager edits forms at `/staff` → "Forms" (questions: text, long text, yes/no, choice, date; required flag; edit makes a new version, keep the questions
in the response). `POST /appointments/{id}/prep-link` and automatic for online and phone bookings; token 32 bytes, hashed, valid until the end of the visit day.
Page `web/app/prepare/[token]`: asks for date of birth first (5 tries, then blocked), then details, medical aid, forms, privacy consent, cost. The app and portal
show the same steps without the link. A changed medical aid clears verification as today.
- [ ] Tests: wrong birth date lock, expired token, unknown token 404, version kept, required answers, child done by parent.

### Task 5: Readiness, cost and documents (4.2–4.5)
**Produces** `readiness(db, appt) -> Readiness(ready: bool, items: list[Item(key, label, state "done"|"missing"|"attention"|"not_needed", detail, fix_link)])`.
Items: details, membership, valid_until (attention if before the visit or within 30 days), dependant_code, benefits, forms, consent, cost, documents
(from `scheme_rules.required_documents`). Cost: tariff of the visit type and, if section 3's `claims.estimate` exists, its split; import it lazily and otherwise show
the fee with "Your medical aid's part is not known yet". `cost_accepted_at` stores the figures shown.
Job `readiness` opens one task `visit_ready:{appt}` for reception 3 days before with what is missing, and closes it when ready. This replaces `verify_aid` tasks
where both would show. Scheme rules editor for the manager. Reception's "Medical aid to verify" card becomes "Getting ready for visits" with every item.
- [ ] Tests: each item state, private patient, task opened once, updated and closed.

### Task 6: Screens and seed
Web reception, book, staff, prepare, portal; app booking, move, confirm, waiting list, prepare. Seed forms, types, urgent slots, waiting list.
- [ ] Build, typecheck, walk through in a browser at desktop and phone size, look at the screenshots.
